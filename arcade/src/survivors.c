// Bruddy Survivors. Native Arcade SDF scene and HUD. SPDX-License-Identifier: MIT
#include "game.h"
#include "store.h"
#include "survivors_art.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define TAU 6.2831853f
#define DARK col_hex(0x070b19)
#define ICE col_hex(0xeaf6ff)
#define MUTED col_hex(0xadc0da)
#define CLEAR col(0,0,0,0)
#define MINT col_hex(0x66ffbf)
#define GOLD col_hex(0xffd96d)
#define PINK col_hex(0xff527e)

typedef struct { Gfx *g; float x,y,k; } Canvas;
typedef struct { const char *name; uint32_t bg, color, secondary; } World;
static const World worlds[SV_HEADS]={
    {"Golden Era",0x152040,0x52edff,0x9c6dff},
    {"Hellfire",0x381626,0xff672e,0xffc445},
    {"Hyperborea",0x0e3250,0x6fd6ff,0x62ffd6},
    {"Hackerman",0x0b2a23,0x28f97b,0x9dffcb},
    {"Vaporwave",0x35164d,0xff71ce,0x27e3ff},
    {"Gamer Girl",0x3c1a3e,0xff619f,0xffb3ed},
    {"Business",0x272b39,0xced4e5,0xaeb5c8},
    {"Zalgo",0x201638,0x00e8ff,0xff2bd6},
};
static const char *const boon_name[SV_HEADS]={
    "Ring pulses", "Fire bursts", "Slow the swarm", "Erase shots",
    "Rapid fire", "Pull in gems", "Freeze the crowd", "Echo bursts"
};
static const char *const use[SV_HEADS]={
    "Catch enemies on both passes.", "Sweep the crowd with fire.",
    "Lead the swarm into the mist.", "Finish a word to pop marked foes.",
    "Line them up on the horizon.", "Grab gems on the beat for range.",
    "Walk away to hit behind you.", "Your echoes fire on their own."
};

static Canvas local(Canvas c,float x,float y,float scale) {
    return (Canvas){c.g,c.x+c.k*x,c.y+c.k*y,c.k*scale};
}
static Canvas at(Canvas c, SvPoint p) { return local(c,p.x,p.y,1); }
static Shape shape_at(Canvas c,int type,float x,float y,float w,float h,float angle,Col fill) {
    Shape b=shape(type,c.x+x*c.k,c.y+y*c.k,w*c.k,h*c.k);
    b.rc=cosf(angle); b.rs=sinf(angle); b.fill=fill;
    return b;
}
static void stroke(Canvas c,Shape b,Col edge,float ew,float glow) {
    b.edge=edge; b.ew=ew*c.k; b.glow=glow*c.k;
    gfx_push(c.g,&b);
}
static void form(Canvas c,int type,float x,float y,float r,float a,Col fill,Col edge,float ew,float glow) {
    stroke(c,shape_at(c,type,x,y,r,r,a,fill),edge,ew,glow);
}
static void panel(Canvas c,float x,float y,float w,float h,float cut,Col fill,Col edge,float ew,float glow) {
    gfx_box(c.g,c.x+x*c.k,c.y+y*c.k,w*c.k,h*c.k,cut*c.k,fill,edge,ew*c.k,glow*c.k);
}
static void line(Canvas c,float x,float y,float u,float v,float r,Col color) {
    gfx_line(c.g,c.x+x*c.k,c.y+y*c.k,c.x+u*c.k,c.y+v*c.k,r*c.k,color,0);
}
static void glow(Canvas c,float x,float y,float r,Col color) {
    gfx_glow(c.g,c.x+x*c.k,c.y+y*c.k,r*c.k,color);
}
static void ring(Canvas c,float radius,float width,Col edge,float bloom,float phase) {
    Shape b=shape_at(c,SH_RING,0,0,radius+width,radius+width,0,CLEAR);
    if (phase>=0) { b.type+=16*SF_CONIC; b.extra[0]=phase; }
    b.p1=radius*c.k;
    stroke(c,b,edge,width,bloom);
}
static void label(Canvas c,int font,float size,const char *str,float x,float y,int align,Col color,float track) {
    gfx_text(c.g,font,c.k*size,str,c.x+c.k*x,c.y+c.k*y,align,color,track);
}
static void text(Canvas c,float x,float y,float px,const char *str,Col color) {
    label(c,FONT_UI_BOLD,px,str,x,y,AL_CENTER,color,.05f);
}
static void bar(Canvas c,float x,float y,float w,float h,float value,Col color) {
    panel(c,x,y,w,h,h*.32f,col_hex(0x283248),CLEAR,0,0);
    float q=w*clampf(value,0,1);
    if (q>0) panel(c,x,y,q,h,fminf(q*.4f,h*.32f),color,CLEAR,0,0);
}
static void plane(Canvas c,float a,float r) {
    form(c,SH_KITE,0,0,r,a,ICE,col_hex(0x78daff),r*.12f,r*.2f);
    line(c,0,0,r*cosf(a),r*sinf(a),r*.06f,col_hex(0x274fb0));
}
static void duck(Canvas c) {
    form(c,SH_OVAL,-7,2,11,0,GOLD,DARK,1,0);
    form(c,SH_OVAL,5,-10,9,0,GOLD,DARK,1,0);
    form(c,SH_TRI,15,-8,5,0,col_hex(0xff7125),CLEAR,0,0);
    form(c,SH_CIRCLE,7,-12,2,0,DARK,CLEAR,0,0);
    line(c,-15,9,5,9,4,GOLD);
    line(c,-13,2,-6,5,3,col_hex(0xff9041));
}
static void icon(Canvas c,int card,Col color) {
    switch (card) {
    case SV_HEAD: sv_face(c.g,c.x,c.y,16*c.k,(SvPose){.time=.8f,.dx=.18f}); break;
    case SV_SHOES:
        for (int i=-1;i<=1;i+=2) {
            line(c,0,0,12*i,-9,2.4f,color); line(c,12*i,-9,17*i,-5,2.4f,color);
            line(c,17*i,-5,15*i,1,2.4f,color); line(c,15*i,1,0,0,2.4f,color);
            line(c,0,0,10*i,14,2.4f,ICE);
        }
        break;
    case SV_SACK:
        form(c,SH_GEM,0,0,17,.32f,color,ICE,2,0);
        form(c,SH_HEX,0,0,7,.52f,DARK,CLEAR,0,0);
        break;
    case SV_UMBRELLA:
        line(c,0,-13,0,14,2,ICE); line(c,0,14,-5,18,2,ICE); line(c,-5,18,-9,14,2,ICE);
        for(int j=-9;j<=9;j++) line(c,2*j,-sqrtf(324-4*j*j),2*j,-1,1.1f,color);
        line(c,0,-16,6,-2,1.2f,ICE);
        break;
    case SV_DUCK: duck(c); break;
    case SV_PLANE_CARD: plane(c,-.64f,20); break;
    case SV_LADDER_CARD:
        for (int k=-1;k<=1;k+=2) line(c,9*k-6,17,9*k+6,-17,2,color);
        for (int j=-2;j<=2;j++) line(c,2*j-8,-6*j,2*j+8,-6*j,1.3f,ICE);
        break;
    case SV_GRIP:
        line(c,-19,-1,19,-1,3,color); line(c,-19,-1,-22,-5,2.5f,color);
        line(c,19,-1,22,-5,2.5f,color);
        for (int i=-1;i<=1;i+=2) form(c,SH_OVAL,11*i,6,4,0,ICE,CLEAR,0,0);
        break;
    case SV_MALLOW:
        line(c,-14,15,12,-13,2,GOLD);
        stroke(c,shape_at(c,SH_BOX,3,-4,11,10,.7f,ICE),color,2,0);
        line(c,-1,-4,7,-4,1.8f,PINK); line(c,3,-8,3,0,1.8f,PINK); break;
    case SV_WIND:
        for(int i=-1;i<=1;i++) {
            line(c,-14+4*i,8*i,9-4*i,8*i,2,color);
            line(c,9-4*i,8*i,13-4*i,8*i-5,2,ICE);
        }
        break;
    case SV_POLE:
        for (int j=-1;j<=1;j+=2) {
            line(c,0,0,j*15,-j*13,3,color);
            line(c,10*j,-17*j,19*j,-8*j,2.2f,ICE);
        }
        form(c,SH_CIRCLE,0,0,4,0,ICE,CLEAR,0,0);
        break;
    case SV_PENCIL:
        line(c,-11,11,12,-12,5,GOLD);
        line(c,-11,11,12,-12,1.4f,ICE);
        form(c,SH_TRI,-15,15,6,2.36f,ICE,CLEAR,0,0);
        line(c,11,-15,15,-11,3,PINK); break;
    case SV_REGEN:
        ring(c,18,2,color,1,-1);
        line(c,-9,0,9,0,3,MINT); line(c,0,-9,0,9,3,MINT);
        break;
    case SV_MUG:
        ring(local(c,11,1,1),7,3,ICE,0,-1);
        panel(c,-15,-7,25,22,3,color,ICE,1,0);
        for(int j=-1;j<=1;j++) line(c,-4+6*j,-12,-1+6*j,-18,1.6f,ICE);
        break;
    case SV_CHAIR:
        line(c,-14,-16,-8,0,3,color); line(c,-8,0,14,0,3,color);
        line(c,-9,2,12,15,2,ICE); line(c,9,2,-12,15,2,ICE);
        break;
    }
}

static Col danger(SvHead w) {
    static const uint32_t colors[SV_HEADS]={0xff5947,0xff572e,0xff6525,0xff3959,
                                          0xff9325,0xffdf31,0xff5030,0xffae26};
    return col_hex(colors[w]);
}

static void shot(Canvas c,const SvShot *b,float t,bool calm,SvHead world) {
    Col light=sv_light(b->head);
    float a=atan2f(b->vel.y,b->vel.x);
    if (b->kind==SV_ZONE) {
        bool fog=b->head==SV_FOG;
        float fade=fminf(1,b->life/32.f), r=b->radius;
        form(c,SH_CIRCLE,0,0,r,0,col_a(light,.025f*fade),col_a(light,.10f*fade),1,0);
        glow(c,0,0,r,col_a(light,.08f*fade));
        for (int k=0;k<6;k++) {
            float f=k*TAU/6+.26f*t+.03f*b->pos.x;
            float x=.75f*r*cosf(f), y=.75f*r*sinf(f);
            if (fog) glow(c,x,y,r*.67f,col_a(light,.19f*fade));
            else line(c,x,y,x+2,y-5-3*sinf(k*3+t*5),1.25f,col_a(GOLD,.65f*fade));
        }
    } else if (b->kind==SV_WAVE) {
        float life=b->life+b->age, q=1-fabsf(2*b->age/life-1);
        float r=b->radius*(calm?1:q);
        ring(c,r,2.8f,col_a(ICE,calm?.48f*q:.68f),calm?0:3,t*.11f);
        if (r>74 && !calm) ring(c,r-7,1,col_a(ICE,.25f),1,t*.11f);
    } else if (b->kind==SV_PLANE) plane(c,a,20);
    else if (b->kind==SV_BALL) icon(local(c,0,0,.74f),SV_SACK,GOLD);
    else if (b->kind==SV_HOSTILE) {
        Col hot=danger(world);
        float r=b->radius, x=cosf(a), y=sinf(a);
        float tail=sv_sq(b->vel)<120*120?2.8f*r:2.1f*r;
        glow(c,0,0,2.4f*r,col_a(hot,.52f));
        line(c,-x*tail,-y*tail,0,0,4,DARK);
        line(c,-x*tail,-y*tail,0,0,2,hot);
        stroke(c,shape_at(c,SH_CAPSULE,0,0,1.4f*r,r,a,hot),DARK,3,0);
        line(c,-.54f*x*r,-.54f*y*r,.62f*x*r,.62f*y*r,.32f*r,ICE);
    } else if (b->head==SV_RING) {
        ring(c,b->radius,4,GOLD,4,-1);
    } else if (b->head==SV_SUN) {
        for(int i=-1;i<=1;i++) line(c,-47,i*9,47,i*9,3.3f,i?light:GOLD);
        glow(c,0,0,52,col_a(light,.6f));
    } else if (b->head==SV_PRISM || b->head==SV_MULLET) {
        bool prism=b->head==SV_PRISM;
        if (prism) panel(c,-13,-6,19,19,0,PINK,CLEAR,0,0);
        panel(c,-10,-9,prism?19:29,19,2,DARK,prism?col_hex(0x1effff):ICE,2,3);
        line(c,-6,-3,5,-3,1.5f,ICE);
        line(c,-6,3,0,3,1.5f,ICE);
    } else {
        for (int j=4;j>=0;j--) {
            float r=(17-2*j);
            Canvas d=local(c,-cosf(a)*j*13,-sinf(a)*j*13,1);
            form(d,SH_KITE,0,0,r,a,col_a(j?light:GOLD,1-j*.14f),col_a(light,.85f-j*.13f),2,5);
        }
    }
}

static Col spectrum(int i);

static Col fused_color(int id) {
    static const unsigned ink[]={0xffdd6c,0xff7133,0x8beaff,0x6bff99,0xffbc48,0xec70ff,0xff445f,0x77e6ff,0xbaff54};
    return col_hex(ink[id]);
}

// Use the attack's geometry for the Stash demonstration as well as play.
static void combined_art(Canvas c,int id,SvPoint d,float size,float k) {
    Col ink=fused_color(id);
    float x=d.x*k,y=d.y*k;
    switch(id) {
    case SV_RING:
        line(c,0,0,d.x,d.y,3,ink);
        for(int i=0;i<2;i++) ring(local(c,i*d.x,i*d.y,1),24,5,ICE,5,-1);
        break;
    case SV_FIRE:
        if(size==0) {
            line(c,0,0,x,y,4,ink);
            form(c,SH_KITE,x,y,15,atan2f(y,x),GOLD,ICE,2,6);
        } else for(int i=0;i<16;i++) {
            SvPoint v=sv_mul(sv_axis(i*TAU/16),size*sqrtf(k));
            line(c,v.x*.62f,v.y*.62f,v.x,v.y,3,col_a(i%2?ink:GOLD,1-k));
            form(at(c,v),SH_DIAMOND,0,0,9*(1-k),0,ICE,CLEAR,0,0);
        }
        break;
    case SV_FOG: case SV_PRISM:
        line(c,0,0,x,y,6,col_a(ink,.52f));
        line(c,0,0,x,y,2,ICE);
        plane(local(c,x,y,1),atan2f(d.y,d.x),24);
        break;
    case SV_CODE:
        line(c,0,0,d.x,d.y,size?2:9,col_a(size?ink:ICE,1-k));
        if(size) {
            panel(c,x-18,y-12,36,24,4,DARK,ink,2,3);
            line(c,x-7,y-6,x+7,y+6,2,ink);
            line(c,x-7,y+6,x+7,y-6,2,ink);
        }
        break;
    case SV_CATS: {
        Canvas box=local(c,x,y-74*sinf(k*TAU*.5f),1);
        panel(box,-20,-28,40,56,6,DARK,ink,3,4);
        ring(local(box,0,7,1),12,3,ICE,2,-1);
        ring(local(box,0,-15,1),4,2,ink,1,-1);
        ring(at(c,d),size*k,4,col_a(ink,1-k),3,-1);
        break;
    }
    case SV_SUN:
        line(c,0,0,d.x,d.y,6,ink);
        line(c,0,0,d.x,d.y,2,ICE);
        if(size) for(int i=0;i<16;i++) line(c,40+i*80,0,40+i*80,-134,2,col_a(ink,.56f));
        break;
    case SV_MULLET:
        for(int i=0;i<8;i++) {
            SvPoint v=sv_mul(sv_axis(i*TAU/8+k),size*(1-.67f*k));
            line(c,v.x,v.y,-v.y,v.x,4,col_a(ink,.86f));
            panel(c,v.x-15,v.y-9,30,18,3,ink,ICE,2,1);
        }
        break;
    case SV_TETHER:
        line(c,0,0,d.x,d.y,2,ink);
        icon(local(c,d.x,d.y,1.3f),SV_SACK,ink);
        break;
    }
}

static void flash(Canvas c,const SvFlash *f,SvHead world,bool calm,bool full) {
    float k=(float)f->age/f->duration, a=1-k;
    Col light=col_a(f->head==SV_CATS?col_hex(0x65efff):sv_light(f->head),a);
    float r=f->radius*(calm?1:sqrtf(k));
    SvPoint d=sv_sub(f->b,f->a);
    switch (f->kind) {
    case SV_COMBINED: combined_art(c,f->species,d,f->radius,k); break;
    case SV_GLINT: {
        float u=f->b.x,v=f->b.y;
        if (!calm) line(c,u*18,v*18,u*r,v*r,1.9f,col_a(MINT,a));
        form(c,SH_DIAMOND,u*r,v*r,6*a,0,col_a(ICE,a),CLEAR,0,0);
        break;
    }
    case SV_ARRIVAL:
        ring(c,r,6,col_a(danger(world),a),calm?0:6,-1);
        if (!calm) ring(c,r*.83f,2,col_a(ICE,a),0,-1);
        break;
    case SV_SPARK: {
        // Broken glass, clinker, ice, code, strips of tape, petals, paper or pixels.
        static const int debris[]={SH_GEM,SH_TRI,SH_DIAMOND,SH_BOX,SH_BOX,SH_OVAL,SH_BOX,SH_BOX};
        Col tint=col_hex(worlds[world].color);
        if (k<.25f) form(c,SH_OVAL,0,0,f->radius*.78f,0,col_a(ICE,.68f*a),CLEAR,0,0);
        if (calm) break;
        int count=f->radius>50?28:full?4:2;
        int fragment=f->species==0?SH_KITE:f->species==1?SH_OVAL:f->species==2?SH_TRI:debris[world];
        for (int j=0;j<count;j++) {
            SvPoint v=sv_axis(j*2.4f+f->a.x);
            float m=r*(1.18f+.36f*(j%4));
            float x=v.x*m+f->b.x*.04f*k, y=v.y*m+f->b.y*.04f*k+23*k*k;
            float width=4+f->species%4;
            float h=world==SV_MULLET?6:world==SV_SUN?1.7f:3;
            float tilt=world==SV_CODE || world==SV_PRISM?0:j+k*5;
            Col piece=world==SV_RING?spectrum(j):j%2?tint:col_hex(worlds[world].secondary);
            stroke(c,shape_at(c,fragment,x,y,width*a,h*a,tilt,col_a(j?piece:ICE,a)),CLEAR,0,0);
        }
        break;
    }
    case SV_LINK:
        line(c,0,0,d.x,d.y,2+f->radius,light);
        line(c,0,0,d.x,d.y,.9f,col_a(ICE,a)); break;
    case SV_LADDER: {
        SvPoint e=sv_unit(d), n={-e.y*32,e.x*32};
        for (int j=-1;j<=1;j+=2) line(c,n.x*j,n.y*j,d.x+n.x*j,d.y+n.y*j,4,col_a(GOLD,a));
        for (int j=0;j<13;j++) {
            SvPoint u=sv_mul(d,j/12.f);
            line(c,u.x-n.x,u.y-n.y,u.x+n.x,u.y+n.y,2.5f,col_a(ICE,a));
        }
        break;
    }
    case SV_SHARD: panel(c,-r,-450,2*r,900,0,col_a(light,.12f*a),light,2,0); break;
    case SV_FAN: {
        float angle=atan2f(f->b.y,f->b.x), width=f->head==SV_CATS?.81f:1.44f;
        for (int j=0;j<3;j++) {
            float length=r*(1-j*.16f);
            SvPoint prev=sv_mul(sv_axis(angle-width),length);
            for (int i=1;i<=20;i++) {
                SvPoint cur=sv_mul(sv_axis(angle-width+2*width*i/20),length);
                line(c,prev.x,prev.y,cur.x,cur.y,2.7f,j==1?col_a(ICE,a):light);
                prev=cur;
            }
        }
        break;
    }
    case SV_HEAL:
        line(c,-7,-54-r*.3f,7,-54-r*.3f,2.4f,col_a(MINT,a));
        line(c,0,-61-r*.3f,0,-47-r*.3f,2.4f,col_a(MINT,a)); break;
    default: ring(c,r,3,f->kind==SV_HIT?col_a(PINK,a):light,calm?0:6,-1); break;
    }
}

static const char *const guardians[SV_HEADS]={
    "Loose Ribbon","The Gate","The Curtain","Firewall","Moonset","The Cat","Reply All","No Signal"
};
static Col spectrum(int i) {
    static const uint32_t colors[]={0xff4545,0xff922b,0xffdf44,0x45da72,0x38d9de,0x5185ff,0xb669ff};
    return col_hex(colors[(unsigned)i%7]);
}

static void floor_art(Canvas c,SvHead w,float t, bool full,SvPoint pos) {
    const World *deck=worlds+w;
    Col a=col_hex(deck->color), b=col_hex(deck->secondary), bg=col_hex(deck->bg);
    panel(c,-780,-405,1560,810,0,bg,CLEAR,0,0);
    if(full) glow(c,-510,-260,980,col_a(a,.21f));
    glow(c,420,270,850,col_a(b,.17f));
    // Work in bounded local cells even after a long, straight run.
    if (w==SV_RING || w==SV_FOG || w==SV_MULLET || w==SV_PRISM) {
        int strands=w==SV_MULLET?30:w==SV_FOG?16:w==SV_PRISM?2:8;
        for (int j=0;j<strands;j++) {
            float prev=0;
            for (int i=-28;i<=28;i++) {
                float x=i*38, y=0;
                Col color=a;
                if (w==SV_RING) {
                    y=j==7?245-.4f*x:145*sinf(x*.004f)+.32f*x+j*6-92;
                    color=spectrum(j==7?1:j);
                } else if (w==SV_FOG) {
                    y=-210+176*sinf(.004f*x+j*.039f+.23f*t)+j*8;
                    color=col_mix(a,b,j/16.f);
                } else if (w==SV_MULLET) {
                    y=-710+j*46+115*cosf(x*.005f+j*.124f)+30*sinf(x*.014f+j*.24f);
                } else {
                    y=j*14-110+31*sinf(x*.007f)+(i%8==0?91:0);
                    color=j?b:a;
                }
                if(i>-28) line(c,x-38,prev,x,y,w==SV_MULLET?1.1f:w==SV_FOG?6:w==SV_RING?3.1f:3.8f,
                                 col_a(color,w==SV_MULLET?.135f:w==SV_FOG?.066f:.31f));
                prev=y;
            }
        }
    }
    Canvas origin=c;
    if (w==SV_CODE || w==SV_SUN) {
        c=local(origin,-fmodf(pos.x,70),-fmodf(pos.y,70),1);
        for (int i=-16;i<=16;i++) {
            line(c,i*70,-690,i*70,690,.85f,col_a(a,.21f));
            line(c,-1120,i*70,1120,i*70,.85f,col_a(b,.2f));
        }
        c=origin;
        if (w==SV_SUN) for(int j=-6;j<=6;j++) {
            float half=sqrtf(1-j*j/49.f)*170;
            line(c,390-half,-185+j*23,390+half,-185+j*23,10,col_a(col_mix(GOLD,a,(j+6)/12.f),.33f));
        }
    }
    c=local(origin,-fmodf(pos.x,101),-fmodf(pos.y,176),1);
    if (w==SV_FIRE || w==SV_CATS) for(int j=-6;j<=6;j++) for(int i=-11;i<=11;i++) {
        float x=i*101+(j%2?50:0), y=j*88;
        if (w==SV_FIRE) {
            Col edge=col_a(a,.09f+.19f*(.5f+.5f*sinf((i+truncf(pos.x/101))*7+(j+2*truncf(pos.y/176))*4+t*.4f)));
            form(c,SH_HEX,x,y,48.7f,0,col_mix(bg,DARK,.11f),edge,2,1.4f);
        } else {
            panel(c,x-46,y-38,92,76,11,col_a(DARK,.26f),col_a(a,.21f),2,0);
            line(c,x-34,y+27,x+34,y+27,1.4f,col_a(a,.107f));
        }
    }
    c=origin;
    // Large landmarks stay behind the action even as the tiled ground pans.
    if(w==SV_RING) {
        for(int i=0;i<8;i++) ring(local(c,-381,105,1),206+i*9,3,col_a(spectrum(i),.18f),0,-1);
    } else if(w==SV_FIRE) {
        for(int j=0;j<3;j++) {
            float x=-910, y=j*301-355;
            for(int i=0;i<23;i++) {
                float nx=x+80, ny=y+35*sinf(i*2.47f+j*3)+12;
                line(c,x,y,nx,ny,6,col_a(a,.1f));
                line(c,x,y,nx,ny,1.4f,col_a(b,.38f));
                if(i%4==2) line(c,x,y,x+28,y-47,1.4f,col_a(a,.31f));
                x=nx; y=ny;
            }
        }
    } else if(w==SV_FOG) {
        for(int i=-17;i<18;i++) {
            float y=-150+175*sinf(.18f*i+.23f*t);
            line(c,i*44,y,i*44,y+150+40*cosf(i),13,col_a(b,.044f));
        }
    } else if(w==SV_CODE) {
        for(int j=0;j<9;j++) {
            float z=27+j*j*5;
            panel(c,401-z,84-z,z*2,z*2,z*.09f,CLEAR,col_a(a,.17f),3.4f,0);
        }
    } else if(w==SV_SUN) {
        for(int j=-18;j<18;j++) {
            float y=-19-fabsf(sinf(j*7.1f))*104;
            panel(c,j*44,y,42,-y,2,col_a(DARK,.54f),col_a(b,.22f),1,0);
            for(int i=1;i<4;i++) line(c,j*44+10,y+i*6,j*44+23,y+i*6,1,col_a(a,.27f));
        }
    } else if(w==SV_CATS) {
        for(int j=0;j<3;j++) {
            float x=j*500-520,y=j==1?180:-132;
            for(int i=0;i<5;i++) {
                float p=i*TAU/5;
                stroke(c,shape_at(c,SH_OVAL,x+71*cosf(p),y+71*sinf(p),66,39,p,col_a(a,.112f)),CLEAR,0,0);
            }
        }
    } else if(w==SV_MULLET) {
        for(int j=0;j<2;j++) {
            Canvas paper=local(c,j?454:-486,j?-112:90,1);
            panel(paper,-123,-146,246,292,9,col_a(b,.07f),col_a(a,.16f),2,0);
            for(int i=-4;i<=4;i++) line(paper,-84,i*26,i%3?45:83,i*26,4,col_a(a,.13f));
        }
    } else {
        for(int i=0;i<9;i++) {
            float x=i*171-710,y=216+44*sinf(i*4);
            panel(c,x,y,128,9,0,col_a(i%2?a:b,.18f),CLEAR,0,0);
            panel(c,x+32,y+17,57,13,0,col_a(i%2?b:a,.16f),CLEAR,0,0);
        }
    }
    Rng rng;
    rng_seed(&rng,619);
    for (int i=0;i<(full?220:98);i++) {
        float x=rng_range(&rng,-1020,1020), y=rng_range(&rng,-590,590);
        x-=pos.x;
        y-=pos.y;
        x-=2040*floorf(x/2040+.5f);
        y-=1180*floorf(y/1180+.5f);
        // Consume the same RNG sequence even for clipped Golden Era bubbles.
        if ((w!=SV_RING || i%6) && (fabsf(x)>825 || fabsf(y)>452)) continue;
        Col color=i%2?a:b;
        if (w==SV_RING && i%6==0) {
            float r=rng_range(&rng,12,56);
            form(c,SH_CIRCLE,x,y,r,0,col_a(spectrum(i),.088f),col_a(spectrum(i),.16f),1,4);
        } else if (w==SV_CODE) {
            for (int k=0;k<5;k++) panel(c,x,y-9*k,3+i%5,5,0,col_a(a,.32f-.059f*k),CLEAR,0,0);
        } else if (w==SV_FIRE) {
            line(c,x,y,x+2,y-5,1.3f,col_a(color,.33f));
            if (i%8==0) line(c,x,y,x+30,y-46,1,col_a(a,.22f));
        } else if (w==SV_CATS) {
            stroke(c,shape_at(c,SH_OVAL,x,y,6,2.8f,i*.43f,col_a(color,.24f)),CLEAR,0,0);
        } else {
            float r=i%9?1.3f:3.1f;
            form(c,w==SV_PRISM?SH_BOX:SH_DIAMOND,x,y,r,0,col_a(color,.31f),CLEAR,0,0);
            if (w==SV_FOG && i%8==0) {
                line(c,x,y-7,x,y+7,.65f,col_a(ICE,.31f));
                line(c,x-5,y,x+5,y,.65f,col_a(ICE,.31f));
            }
        }
    }
}

// The shadow and center of every creature follow the simulation's contact disc.
// A long nose and a pair of streamers identify a charger in every Deck.
static void lens(Canvas c,float x,float y,float rx,float ry,float a,Col color) {
    stroke(c,shape_at(c,SH_OVAL,x,y,rx,ry,a,color),CLEAR,0,0);
}

// Model parts in the same 16-unit contact space as the rest of the cast.
static void shell(Canvas c,float x,float y,float rx,float ry,float angle,Col body,Col edge,float width) {
    stroke(c,shape_at(c,SH_OVAL,x,y,rx,ry,angle,body),edge,width,0);
}

static void joint(Canvas c,float x,float y,float u,float v,float r,Col paint) {
    float a=atan2f(v-y,u-x);
    stroke(c,shape_at(c,SH_TUBE,(x+u)/2,(y+v)/2,hypotf(u-x,v-y)/2+r,r,a,paint),CLEAR,0,0);
}

// Continuous feet and wings follow world distance. Only breathing runs on time.
// Contact attacks use distance to the contact disc, ranged ones the attack timer.
typedef struct {
    float step, swing, idle, wind, strike, settle;
    bool slam;
} Gait;
static Gait gait(const SvFoe *f,const Survivors *s,bool calm) {
    static const float stride[]={54,87,78,65,295,74,85,120};
    Gait g={0};
    bool boss=f->kind==SV_BOSS;
    float cycle=f->kind==SV_MITE && f->brood==1?(s->world==SV_CATS?TAU*14:32):stride[f->kind];
    float a=f->travel*TAU/cycle+f->serial*2.39996f;
    if (!calm) {
        g.step=sinf(a);
        g.swing=cosf(a);
        g.idle=sinf(f->age*.045f+f->serial);
    }
    float duration=boss?42:26;
    if (boss) {
        g.slam=f->recovery?!s->slamming:s->slamming;
        g.wind=clampf(1-s->next_fan/(g.slam?(float)SV_WINDUP:84.f),0,1);
    } else if (f->kind==SV_MINI || f->kind==SV_ORBIT) {
        if (f->action) g.wind=1-f->action/72.f;
    } else if (f->kind==SV_DART) {
        g.wind=fmaxf(0,(146-f->action)/72.f)*(f->action>74);
        g.strike=f->action && f->action<=74;
    } else if (!f->recovery) {
        float gap=sqrtf(sv_sq(sv_sub(f->pos,s->pos)))-f->radius-11;
        g.wind=clampf(1-gap/58,0,1);
        g.strike=clampf(1-gap/14,0,1);
        g.wind*=1-g.strike;
    }
    if (f->recovery) {
        g.settle=f->recovery/duration;
        g.strike=clampf((g.settle-.53f)*2.5f,0,1);
    }
    return g;
}

static void embers(Canvas c,const SvFoe *f,Gait g) {
    Col yellow=col_hex(0xffdc54),red=col_hex(0xff5121),charcoal=col_hex(0x211629);
    float j=g.step,u=g.swing,side=f->aim.x<0?-1:1,hit=g.strike;
    if (!f->brood) {
        // A bounding spark with a single broad flame and trailing feet.
        float up=fmaxf(0,j);
        c=local(c,side*(4*hit-2*g.wind),-9*up+4*g.wind,1);
        for(int k=-1;k<=1;k+=2)
            line(c,k*5,5,k*7-side*up*5,12-4*up,2.8f,yellow);
        form(c,SH_KITE,-side*(4+3*u),-10,14,-1.57f-side*(.35f+.22f*u),red,DARK,2,0);
        shell(c,0,0,13+2*g.wind,12-3*g.wind,0,red,DARK,2.3f);
        lens(c,side*2,2,10,8+hit*2,0,yellow);
        for(int k=-1;k<=1;k+=2) lens(c,k*4+side*3,1,2,3.7f,-.25f*k,DARK);
    } else if (f->brood==1) {
        // Coal scarab. Alternating tripods, a brass seam and two jaws.
        for(int k=-1;k<=1;k+=2) {
            for(int n=-1;n<=1;n++) {
                float x=n*10+k*j*(n?4:-4);
                line(c,n*7,k*5,x,k*(11+u*(n?2:-2)),2.1f,col_hex(0xff9550));
            }
            line(c,side*11,k*3,side*(17+4*hit),k*(6+3*g.wind-4*hit),2,ICE);
        }
        shell(c,-side*2,0,13,10,0,charcoal,col_hex(0xffac6b),2.2f);
        line(c,-side*11,0,side*3,0,2.1f,red);
        lens(c,side*7,0,6,8,0,DARK);
        for(int k=-1;k<=1;k+=2) lens(c,side*9,k*3,2,2,0,yellow);
    } else {
        // Ash moth. Wings fold vertically before a dive.
        c=local(c,0,-5+3*u+6*hit,1);
        float spread=9+j*4-4*g.wind+3*hit;
        for(int k=-1;k<=1;k+=2) {
            shell(c,spread*k,-4+j*4,spread*.71f,11,k*(.73f+.4f*j),col_hex(0xffebc5),DARK,2);
            lens(c,k*spread,-3+j*4,3.2f,4.1f,k*.5f,col_hex(0xbd4e53));
        }
        shell(c,0,1,5,10,0,charcoal,DARK,1.4f);
        lens(c,0,-3,3.6f,3.6f,0,red);
    }
}

// The horn highlight follows the curve from each brow to its tip.
static void furnace(Canvas c,Gait g) {
    float breath=g.idle+.46f*g.step;
    float raise=g.slam?g.wind*13-g.strike*3:0;
    float roar=g.slam?0:g.wind+g.strike;
    c=local(c,0,2*g.strike-3*g.wind,1);
    Col iron=col_hex(0x251625), steel=col_hex(0x503044), copper=col_hex(0xb84b34);
    Col lip=col_hex(0xff9352), coal=col_hex(0xff3b14), heat=col_hex(0xffdc85);
    for (int j=-1;j<=1;j+=2) {
        float lift=fmaxf(0,j*g.step);
        Canvas arm=local(c,1.65f*g.swing*j,-6*lift-raise,1+.12f*g.strike);
        shell(arm,13*j,4,7,10,-j*.29f,iron,lip,.56f);
        for (int n=0;n<3;n++) {
            float x=j*(13+n*1.45f),y=1+n*3;
            shell(arm,x,y,6.7f,3.5f,j*.36f,steel,copper,.54f);
            line(arm,x-4*j,y-1.35f,x+3*j,y+1,.38f,coal);
        }
        shell(arm,16*j,11,6.3f,5.6f,.25f*j,iron,lip,.55f);
        for (int n=-1;n<=1;n++) {
            float x=(16+3.6f*n)*j;
            joint(arm,x,11,x-.45f*j,15-abs(n),1.75f,steel);
            form(arm,SH_TRI,x-.5f*j,16-abs(n),1.45f,TAU/4,lip,DARK,.25f,0);
        }
    }
    shell(c,0,6,13,12,0,iron,lip,.6f);
    for (int i=0;i<3;i++)
        shell(c,0,13-i*2,9+i,4,0,steel,copper,.46f);
    Canvas h=local(c,2.2f*g.step,breath*.9f-1-g.wind*4+2*g.strike,1+.06f*roar);
    shell(h,0,-2,13,12,0,steel,lip,.6f);
    for (int j=-1;j<=1;j+=2) {
        // Paint each continuous band before the next narrower one.
        for (int band=0;band<3;band++) {
            float x=9,y=-5;
            for(int u=1;u<=15;u++) {
                float t=u/15.f, r=4.7f*(1-t)+.27f;
                float nx=9+12*sinf(t*1.94f), ny=-5-15*t*t;
                float offset=band==2?.38f:0;
                line(h,(x+offset*r)*j,y,(nx+offset*r)*j,ny,
                     band==0?r+.39f:band==1?r:r*.32f,
                     band==0?lip:band==1?iron:col_mix(copper,heat,t));
                x=nx; y=ny;
            }
        }
        shell(h,j*9,2,4.7f,9.4f,j*.36f,iron,copper,.58f);
        for (int i=0;i<3;i++)
            joint(h,(8+i*.75f)*j,6-i*3,(10+i*.75f)*j,4-i*3,.53f,coal);
        shell(h,j*5.8f,-1,5.5f,3.25f,-j*.42f,DARK,copper,.35f);
        lens(h,j*5.45f,-1,3.7f,1.38f,-j*.42f,coal);
        lens(h,j*5.45f,-1,2.6f,.75f,-j*.42f,heat);
        joint(h,j*2,-3,j*11,-7,1.6f,steel);
        line(h,j*2,-2,j*11,-6,.38f,lip);
        form(h,SH_TRI,8*j,10,2.8f,-TAU/4,heat,iron,.48f,0);
    }
    form(h,SH_DIAMOND,0,-7,5.6f,0,iron,copper,.55f,0);
    form(h,SH_DIAMOND,0,-7,2.6f,0,coal,lip,.45f,.4f);
    shell(h,0,9,8,5.6f+3*roar,0,DARK,copper,.68f);
    for (int i=-3;i<=3;i++) {
        float y=11.8f-.32f*i*i+.47f*breath+3*roar;
        line(h,i*1.72f,7,i*1.72f,y,.54f,coal);
        line(h,i*1.72f,7,i*1.72f,y-1,.29f,heat);
    }
    shell(h,0,4,7.4f,3.65f,0,steel,lip,.58f);
    for (int j=-1;j<=1;j+=2)
        shell(h,3.45f*j,4,1.72f,1.05f,j*.23f,DARK,coal,.34f);
    glow(h,0,6,11,col_a(coal,.16f+.06f*breath+.64f*roar));
}

static void dj_cat(Canvas c,Gait g) {
    float beat=g.step+.36f*g.idle;
    Col coat=col_hex(0x211536), pad=col_hex(0x443069), trim=col_hex(0xff99f7);
    Col milk=col_hex(0xffeacd), hot=danger(SV_CATS), foam=col_hex(0x81eeff);
    // Raised, curling tail and a deck with two spinning vinyl platters.
    for (int i=0;i<18;i++) {
        float a=i*.22f;
        lens(c,16+7*sinf(a),6+8*cosf(a)+beat*.4f*i/4,2.45f,2.45f,0,trim);
        lens(c,16+7*sinf(a),6+8*cosf(a)+beat*.4f*i/4,1.9f,1.9f,0,i<14?pad:milk);
    }
    shell(c,0,6,13,11,0,coat,trim,.62f);
    Canvas h=local(c,0,-4+beat*.72f,1);
    ring(h,13,1.9f,foam,0,-1);
    for (int j=-1;j<=1;j+=2) {
        form(h,SH_TRI,10*j,-8,9,-TAU/4+j*.36f,coat,trim,.65f,0);
        form(h,SH_TRI,10*j,-8,5.7f,-TAU/4+j*.36f,pad,trim,.32f,0);
    }
    shell(h,0,0,14,10.5f,0,coat,trim,.6f);
    for (int j=-1;j<=1;j+=2) {
        shell(h,14*j,.2f,3.45f+(!g.slam?g.wind*2:0),6.1f,-j*.1f,pad,DARK,.8f);
        line(h,15*j,-3,15*j,3,1,foam);
        shell(h,5.5f*j,-1,3.55f,3.15f,-j*.38f,hot,DARK,.55f);
        lens(h,5.1f*j,-1,.85f,2.7f,0,coat);
        line(h,2*j,-3,9*j,-5.8f,.85f,trim);
        for (int i=0;i<2;i++) line(h,j*7,3+i*2,j*18,2+i*5,.34f,milk);
        lens(h,2*j,4,2.8f,2,0,milk);
        form(h,SH_TRI,j*3,6,1.35f,TAU/4,milk,DARK,.23f,0);
    }
    form(h,SH_TRI,0,3,1.45f,TAU/4,trim,DARK,.3f,0);
    panel(c,-19,8,38,10,2,coat,foam,.55f,0);
    for (int j=-1;j<=1;j+=2) {
        shell(c,j*10,13,7,3.8f,0,DARK,trim,.7f);
        lens(c,j*10+beat*2,13,2,1.3f,0,hot);
        Canvas paw=local(c,7*j,8+j*beat*1.8f-(g.slam?6:2)*g.wind+g.strike*3,1+.3f*g.strike);
        shell(paw,0,0,5,3.4f,0,pad,trim,.5f);
        for(int i=-1;i<=1;i++) lens(paw,i*2.5f,1.6f,1.2f,1.9f,0,milk);
    }
    for(int j=-1;j<=1;j++)line(c,j*1.6f,16,j*1.6f,13+beat*j,.48f,hot);
}

static void playroom(Canvas c,const SvFoe *f,Gait g) {
    Col pink=col_hex(0xff7dc5), velvet=col_hex(0x611947),vanilla=col_hex(0xffe393);
    Col aqua=col_hex(0x62dfff),lilac=col_hex(0xc4a0ff);
    float side=f->aim.x<0?-1:1,step=g.step, p=g.wind,hit=g.strike;
    if (!f->brood) {
        // A stalking kitten lowers its chin, then springs with both paws.
        c=local(c,side*(5*hit-3*p),3*p-6*hit-2*fabsf(step),1);
        line(c,-8*side,5,-16*side,1,3,pink);
        line(c,-16*side,1,-side*(16+3*g.swing),-9,3,pink);
        for(int j=-1;j<=1;j+=2) {
            lens(c,j*6+step*3+hit*side*6,10-step*j*3,4,4,0,vanilla);
            form(c,SH_TRI,j*8,-8,9,-1.57f+j*.41f,pink,DARK,2,0);
        }
        shell(c,0,1,14,10-2*p,0,pink,DARK,2);
        for(int j=-1;j<=1;j+=2) lens(c,j*5+side*2,0,2.3f,4,0,velvet);
        lens(c,side*2,5,2,1.5f,0,ICE);
    } else if (f->brood==1) {
        // A runaway ball of wool. The band winds once per circumference.
        float a=atan2f(g.step,g.swing)*side;
        line(c,-side*7,7,-side*19,9+step*4,2.5f,aqua);
        shell(c,0,0,14+2*p,14-3*p,0,col_hex(0x2860ce),DARK,2.4f);
        for(int j=-1;j<=1;j+=2) {
            float x=j*5*cosf(a),y=j*5*sinf(a);
            lens(c,x,y,2.8f,12,a,aqua);
        }
        lens(c,side*3,0,10,5+hit*3,0,DARK);
        for(int j=-1;j<=1;j+=2) lens(c,j*4+side*4,0,2.2f,3,0,ICE);
    } else {
        c=local(c,0,3*g.swing+7*hit-6*p,1);
        for(int j=-1;j<=1;j+=2)
            shell(c,11*j,-4+8*step,6,12,j*(1.45f+.85f*step),lilac,DARK,2);
        shell(c,0,0,10,12,0,vanilla,DARK,2);
        form(c,SH_TRI,6*side,4,6,side>0?0:TAU/2,col_hex(0xfa6237),DARK,1,0);
        lens(c,side*3,-4,3,3.3f,0,DARK);
    }
}

static void queen_bee(Canvas c,const SvFoe *f,Gait g) {
    Col gold=danger(SV_CATS),wing=col_hex(0x9ce4ff),body=col_hex(0x4c234d);
    float buzz=g.step+.55f*g.idle;
    c=local(c,0,-2*buzz-4*g.wind+3*g.strike,1);
    for(int j=-1;j<=1;j+=2) {
        shell(c,j*14,-4+4*buzz,13,6,j*(.49f*buzz-.53f),wing,DARK,1.3f);
        shell(c,j*13,4+2*buzz,9,4,j*.35f,ICE,body,.9f);
        line(c,j*5,0,j*(14+3*g.wind),7+2*j*buzz,1.9f,body);
        lens(c,j*(14+3*g.wind),7+2*j*buzz,3,3,0,gold);
    }
    form(c,SH_KITE,0,16,6+g.strike*5,TAU/4,ICE,DARK,.9f,0);
    shell(c,0,5,10,11,0,gold,DARK,1.1f);
    for(int n=0;n<2;n++) line(c,-8+n*2,6+n*5,8-n*2,6+n*5,1.6f,body);
    shell(c,0,-5,12,10,0,body,gold,1.3f);
    for(int j=-1;j<=1;j+=2) {
        lens(c,j*5,-5,3.3f,4+g.wind,0,ICE);
        lens(c,j*4,-4,1.6f,3,0,DARK);
    }
    for(int j=-1;j<=1;j++)form(c,SH_TRI,j*5,-15,5,-1.57f+.4f*j,gold,body,.7f,0);
    lens(c,0,1,3+g.wind,2+g.strike,0,gold);
    panel(c,-24,-32,48,8,2,DARK,gold,.9f,0);
    bar(c,-22,-30.5f,44,5,f->hp/f->maxhp,gold);
}

static void pack(Canvas c,const SvFoe *f,SvHead w,Gait g) {
    float step=g.step;
    bool fire=w==SV_FIRE;
    Col edge=col_hex(fire?0xffae58:0xffacf6),plate=col_hex(fire?0x77232a:0x623897);
    Col shine=col_hex(fire?0xffde93:0x99eaff),hot=danger(w);
    float a=atan2f(f->aim.y,f->aim.x),side=f->aim.x<0?-1:1;
    if (f->kind==SV_BOSS) {
        if (fire) furnace(c,g); else dj_cat(c,g);
        return;
    }
    switch (f->kind) {
    case SV_MITE:
        if (fire) embers(c,f,g); else playroom(c,f,g);
        break;
    case SV_DART: {
        // A long charging profile: a coal hound or a hare with swept ears.
        if (fire) { plate=col_hex(0x100d16); edge=col_hex(0xea4819); }
        float lean=6*g.strike-3*g.wind;
        c=local(c,-side*g.wind*4,g.wind*6-3*g.strike,1);
        for (int j=-1;j<=1;j+=2) {
            float stride=j*(13+6*step+lean);
            joint(c,j*7,2,stride,10+step*j*3,2.7f,edge);
            line(c,stride,10+step*j*3,stride+side*5,10+step*j*3,1.6f,shine);
        }
        if (fire) {
            line(c,-8*side,0,-24*side,-7+4*step,2.7f,hot);
            form(c,SH_KITE,-24*side,-8+4*step,8,side>0?3.6f:-.46f,edge,hot,1,0);
        } else {
            lens(c,-14*side,-2,6,6,0,shine);
            for(int j=0;j<2;j++) shell(c,side*(6-j*4),-15+j*5,14,3.4f,side*(.7f-.38f*j+.13f*step),plate,edge,1.6f);
        }
        shell(c,0,0,16,7,side*.21f,plate,edge,1.9f);
        if(fire) {
            line(c,-12*side,-7,7*side,-5,2.6f,hot);
            for(int n=0;n<3;n++) form(c,SH_KITE,side*(n*5-8),-8,6+step,-1.57f-side*.58f,hot,CLEAR,0,0);
            form(c,SH_TRI,9*side,-10,7,-1.8f,plate,edge,1.2f,0);
        }
        shell(c,(13+lean)*side,-4,10,7,side*.13f,plate,edge,1.5f);
        line(c,(12+lean)*side,-5,(16+lean)*side,-3,2.3f,shine);
        if(fire)form(c,SH_TRI,(19+lean)*side,3,3,TAU/4,shine,CLEAR,0,0);
        break;
    }
    case SV_TANK:
        if (fire) { plate=col_hex(0x171722); edge=col_hex(0xaa8791); shine=col_hex(0xff9660); }
        for(int j=-1;j<=1;j+=2) {
            float y=12+j*step*3+g.strike*3;
            panel(c,9*j-6,y-3,12,8,2,DARK,edge,1.1f,0);
            if(fire) {
                panel(c,j*10-3,-19,6,13,1,plate,edge,1,0);
                line(c,j*10-3,-17,j*10+3,-17,1,hot);
            } else shell(c,11*j,-11,6,6,0,plate,edge,1.5f);
            shell(c,j*16,2+j*step*4-g.wind*12+6*g.strike,6,10,-j*.27f,plate,edge,1.4f);
        }
        if (fire) {
            c=local(c,0,-g.wind*5+g.strike*3,1);
            panel(c,-15,-11,30,24,5,plate,edge,1.6f,0);
            panel(c,-12,1,24,9,2,hot,shine,1,2);
            for(int j=-2;j<=2;j++) line(c,j*4,2,j*4,9,1.1f,DARK);
            for(int j=-1;j<=1;j+=2) line(c,j*4,-3,j*10,-6,1.8f,shine);
        } else {
            shell(c,0,0,16,14+g.wind*2,0,col_hex(0x8656bf),shine,1.7f);
            for(int j=-1;j<=1;j+=2) lens(c,j*6,-5,2,2,0,shine);
            shell(c,0,5,6+step*.7f+g.strike*3,6+step*.7f+g.strike*3,0,DARK,shine,1);
            lens(c,0,4,2,2,0,edge);
        }
        break;
    case SV_NOTE:
        if (fire) {
            // A suspended bell with loose, reaching tentacles.
            for(int j=-1;j<=1;j++) {
                float x=j*(8+g.wind*6-g.strike*5)+step*4;
                line(c,j*6,2,x,12,2,edge);
                line(c,x,12,j*7-step*4,20-abs(j)*4+g.strike*9,1.65f,hot);
            }
            shell(c,0,-5,13,12,0,plate,edge,1.6f);
            line(c,-13,2,13,2,2,edge);
            for(int j=-1;j<=1;j+=2) lens(c,j*5,-6,2.4f,4,0,shine);
        } else {
            for(int j=-1;j<=1;j+=2) for(int k=-1;k<=1;k++) {
                float y=10*k+j*step*3+g.strike*7-g.wind*4;
                line(c,j*7,0,j*16,y-5,1.8f,edge);
                line(c,j*16,y-5,j*19,y+2,1.5f,shine);
            }
            shell(c,0,-6,10,10,0,plate,edge,1.2f);
            for(int j=-1;j<=1;j+=2) lens(c,j*5,-6,5,3,-j*.6f,edge);
            shell(c,0,6,11,8,0,plate,shine,1.2f);
            for(int j=-1;j<=1;j+=2) lens(c,j*4,6,2,3,0,hot);
        }
        break;
    case SV_ORBIT: {
        // The open bore follows the locked bearing as the shot winds up.
        float x=cosf(a),y=sinf(a),charge=g.wind;
        c=local(c,-5*x*g.strike,-5*y*g.strike,1+.14f*charge);
        if (!fire) {
            // Forks bend back under tension. The pouch snaps past the tips.
            float draw=8-12*g.wind+8*g.strike;
            for(int j=-1;j<=1;j+=2) {
                float u=10*x-j*14*y,v=10*y+j*14*x;
                line(c,-10*x,-10*y,u,v,3.4f,edge);
                line(c,u,v,draw*x,draw*y,1.6f,shine);
                lens(c,u,v,4,4,0,hot);
                lens(c,-9*x-j*y*6,-9*y+j*x*6+step*j*3,5,5,0,plate);
            }
            shell(c,-7*x,-7*y,9,9,0,plate,shine,1.6f);
            lens(c,-5*x,-5*y,4,4,0,ICE);
            lens(c,-3*x,-3*y,2,3,0,DARK);
            shell(c,draw*x,draw*y,4+charge*2,4+charge*2,0,hot,DARK,1.2f);
            break;
        }
        for(int j=-1;j<=1;j+=2) {
            line(c,4*j,3,12*j,12+step*j,2.3f,edge);
            line(c,12*j,12+step*j,16*j,12+step*j,1.6f,shine);
        }
        panel(c,-11,-9,22,18,4,plate,edge,1.6f,0);
        float recoil=9*g.strike;
        c=local(c,-x*recoil,-y*recoil,1);
        if (g.strike>.1f) form(c,SH_KITE,34*x,34*y,g.strike*10,a,shine,hot,1,2);
        stroke(c,shape_at(c,SH_BOX,14*x,14*y,10,4+charge*2,a,plate),edge,1.5f,0);
        shell(c,23*x,23*y,3.8f,6,a,DARK,shine,1.4f);
        lens(c,23*x,23*y,2.2f,2+charge*2,a,hot);
        lens(c,0,0,5,5,0,shine);
        lens(c,x*2,y*2,2.8f,3.8f,0,DARK);
        break;
    }
    case SV_WEAVER:
        for(int j=-1;j<=1;j+=2) {
            float y=-7+step*8+g.strike*9-g.wind*4;
            if(fire) {
                plate=col_hex(0x48264c); edge=col_hex(0xff7898);
                form(c,SH_KITE,12*j,y,13,j<0?3.8f:-.65f,plate,edge,1.5f,0);
                line(c,5*j,2,12*j,y+8,1.5f,hot);
            } else {
                shell(c,10*j,y,7,12,j*.62f,plate,edge,1.6f);
                shell(c,9*j,7,6,6,0,plate,shine,1.4f);
                lens(c,12*j,y,2.5f,4,j*.62f,edge);
            }
        }
        shell(c,0,1,6,10,0,plate,edge,1.1f);
        for (int j=-1;j<=1;j+=2) lens(c,j*2.5f,-2,1.4f,2.5f,0,shine);
        break;
    default: break;
    }
}

static void claw_crab(Canvas c,const SvFoe *f,SvHead w,Gait g) {
    float step=g.step+.4f*g.idle;
    Col hot=danger(w), armor=col_hex(w==SV_FIRE?0x3a1721:0x24132e);
    Col tip=col_white_hot(hot,.65f);
    float gape=g.wind-g.strike*.75f;
    lens(c,0,14,26,6,0,col(0,0,.04f,.75f));
    for(int j=-1;j<=1;j+=2) {
        for (int n=0;n<3;n++) {
            float x=j*(12+4*n), y=11-n*3+step*j*(n%2?1:-1);
            line(c,7*j,4,x,y,1.8f,armor);
            line(c,x,y,x+2*j,y+5,1.15f,hot);
        }
        line(c,10*j,3,20*j,-5,3.5f,armor);
        line(c,10*j,3,20*j,-5,1.1f,hot);
        Canvas p=local(c,21*j,-8+step*j-3*gape,1);
        shell(p,0,1,6.1f,6.5f,0,armor,hot,1.4f);
        for(int n=-1;n<=1;n+=2) {
            float x=n*(4+3*gape);
            joint(p,4*n,0,x,-6,2.2f,hot);
            form(p,SH_TRI,x,-8,2.7f,-TAU/4-n*.4f,tip,armor,.45f,0);
        }
        if (w==SV_FIRE) form(c,SH_TRI,10*j,-7,6,-TAU/4+j*.3f,armor,hot,1,0);
        else shell(c,10*j,-8,4,5,j*.4f,armor,tip,.9f);
    }
    shell(c,0,0,14,11,0,armor,hot,1.5f);
    for (int j=-1;j<=1;j+=2) {
        line(c,4*j,-4,9*j,-7,1.55f,tip);
        line(c,7*j,2,11*j,0,.85f,hot);
        form(c,SH_TRI,7*j,8,2.6f,TAU/4,tip,CLEAR,0,0);
    }
    float core=3.9f+.54f*step+gape;
    glow(c,0,3,12,col_a(hot,.4f+.13f*step));
    form(c,w==SV_FIRE?SH_GEM:SH_DIAMOND,0,3,core,0,hot,tip,.85f,1);
    lens(c,0,3,1.6f,2.5f,0,ICE);
    panel(c,-24,-32,48,8,2,DARK,hot,.9f,0);
    bar(c,-22,-30.5f,44,5,f->hp/f->maxhp,hot);
}

// Tiny silhouettes use broad color blocks and a single moving feature.
// Each row follows the same order as the director's fronts, files and flocks.
static void shoal(Canvas c,const SvFoe *f,SvHead w,Gait g) {
    float k=g.step,u=g.swing,h=g.strike,p=g.wind,jaw=1+3*h;
    float side=f->aim.x<0?-1:1;
    int b=f->brood;
    Col blue=col_hex(0x5bdafa),rose=col_hex(0xf760a2),purple=col_hex(0x9455e9);
    Col ink=col_hex(0x201631),hot=danger(w);
    c=local(c,side*(6*h-3*p),3*p-4*h,1+.08f*p);
    switch(w) {
    case SV_RING:
        if (!b) { // Marching bell, clapper on the offbeat.
            line(c,0,-8,4*k,-15,3,GOLD);
            shell(c,0,0,12,13,0,GOLD,DARK,2);
            line(c,-13,8,13,8,3.6f,col_hex(0xeb7e27));
            lens(c,-6*k,12,4,4,0,ICE);
            lens(c,side*2,-1,6,4+jaw,0,DARK);
        } else if (b==1) { // Winding silk serpent.
            for(int i=4;i>=0;i--) {
                float y=(i+1)*(i%2?k:u)*1.65f;
                shell(c,(9-i*7)*side,y,9-i,9-i,0,i%2?purple:blue,DARK,1.6f);
            }
            lens(c,side*11,u,3,4,0,ink);
        } else { // Paired ribbon tails.
            for(int j=-1;j<=1;j+=2) {
                line(c,0,1,j*12,13+j*6*k,3.5f,rose);
                shell(c,j*9,-5+4*u,9,6,j*(.6f+k*.7f),rose,DARK,2);
            }
            shell(c,0,0,7,9,0,ink,GOLD,2);
            lens(c,0,0,4,2+jaw,0,ICE);
        }
        break;
    case SV_FOG:
        if (!b) { // Waddling penguin.
            c=local(c,3*k,-3*fabsf(k),1);
            for(int j=-1;j<=1;j+=2) lens(c,j*6,11+j*4*k,6,3,0,GOLD);
            shell(c,0,-1,11,15,.2f*k,ink,blue,2);
            lens(c,0,4,8,8,0,ICE);
            for(int j=-1;j<=1;j+=2) lens(c,j*4,-6,2,3,0,ICE);
            form(c,SH_TRI,side*2,-1,5,TAU/4,GOLD,CLEAR,0,0);
        } else if(b==1) { // Belly-sliding seal.
            for(int j=-1;j<=1;j+=2)lens(c,-15*side,j*4+4*u,7,4,j*.6f,blue);
            shell(c,0,2,15,8,.15f*k,blue,DARK,2);
            shell(c,9*side,-3+3*k,8,8,0,ICE,DARK,1.7f);
            lens(c,11*side,-4+3*k,2.6f,3,0,DARK);
        } else {
            for(int j=-1;j<=1;j+=2)
                form(c,SH_KITE,j*13,6*k,11,(j<0?TAU/2:0)+j*k,ICE,DARK,2,0);
            shell(c,0,1,10,12,0,col_hex(0x7473bb),DARK,2);
            for(int j=-1;j<=1;j+=2) {
                lens(c,4*j,-2,5,6,0,GOLD);
                lens(c,4*j,-2,2,4,0,ink);
            }
        }
        break;
    case SV_CODE:
        if (!b) { // Glitchy walking terminals.
            for(int j=-1;j<=1;j+=2)
                panel(c,j*8-4,6+j*4*k,8,9,1,blue,DARK,1,0);
            panel(c,-13,-11,26,20,2,ink,blue,2.7f,0);
            line(c,-6,-6,-2,-2,2,ICE);
            line(c,-2,-2,-6,2,2,ICE);
            line(c,3,2,8,2,2,hot);
        } else if (b==1) { // A packet train uncoils in square segments.
            for(int i=3;i>=0;i--)
                panel(c,(10-i*9)*side-6,(i%2?u:k)*5-6,13,13,1,i?purple:rose,DARK,2,0);
            lens(c,11*side,k*5,3,4,0,DARK);
        } else {
            for(int j=-1;j<=1;j+=2) {
                line(c,j*5,2,j*13,-7,2,ICE);
                line(c,j*13-7*u,-9,j*13+7*u,-9,2,GOLD);
            }
            panel(c,-10,-3,20,14,4,ink,GOLD,2.5f,0);
            lens(c,side*2,4,4+jaw,4,0,hot);
        }
        break;
    case SV_SUN:
        if (!b) { // Side-stepping neon crabs.
            for(int j=-1;j<=1;j+=2) {
                line(c,6*j,1,j*(13+3*k),10+4*j*u,2.6f,rose);
                lens(c,j*14,-4+5*k*j,5,7,j*.35f,rose);
            }
            shell(c,0,0,12,9,0,rose,DARK,2);
            for(int j=-1;j<=1;j+=2)lens(c,5*j,-4,2.5f,4,0,ink);
        } else if(b==1) { // Reef fish.
            form(c,SH_TRI,-14*side,5*k,9,side>0?0:TAU/2,GOLD,DARK,2,0);
            shell(c,1,0,14,10,side*.24f*u,blue,DARK,2);
            line(c,-4*side,-6,-4*side,6,2.5f,ICE);
            lens(c,7*side,0,3,3+jaw,0,ink);
        } else {
            for(int i=-1;i<=1;i++) line(c,i*6,0,i*7+5*k,14+u*i*4,2,blue);
            shell(c,0,-4,13+3*u,10-2*u,0,purple,DARK,2);
            line(c,-9,-3,9,-3,2.5f,GOLD);
        }
        break;
    case SV_MULLET:
        if (!b) { // Coffee cup on spring legs.
            for(int j=-1;j<=1;j+=2)line(c,j*6,3,j*7,13+k*j*4,2.6f,ICE);
            ring(local(c,11,1,1),6,3,ICE,0,-1);
            panel(c,-10,-9,21,17,3,ICE,DARK,2,0);
            line(c,-11,-10,11,-10,3,col_hex(0x985331));
            for(int j=-1;j<=1;j+=2)lens(c,4*j,-1,2,4,0,DARK);
        } else if(b==1) { // Rolling briefcase.
            panel(c,-6,-12,12,9,2,DARK,GOLD,2,0);
            panel(c,-15,-7,30,16,3,ink,GOLD,2,0);
            for(int j=-1;j<=1;j+=2) {
                lens(c,j*8,10,4,4,0,GOLD);
                lens(c,j*8+2*k,10+2*u,1.8f,1.8f,0,ink);
                lens(c,j*6,0,3,3,0,ICE);
            }
        } else {
            for(int j=-1;j<=1;j+=2)
                form(c,SH_KITE,j*9,-3+5*k,13,j*(1.5f+.7f*k)-1.57f,ICE,DARK,2,0);
            panel(c,-6,-6,12,16,2,hot,ink,2,0);
            lens(c,0,0,4,3,0,ink);
        }
        break;
    case SV_PRISM:
        if (!b) { // Skittering disembodied hand.
            for(int i=-2;i<=2;i++)
                line(c,i*4,3,i*5+3*k,13-abs(i)*2+3*u*(i%2?1:-1),2,rose);
            shell(c,0,-2,12,10,.28f*k,rose,DARK,2);
            lens(c,side*3,-2,6,6,0,ICE);
            lens(c,side*4,-2,2,4,0,DARK);
        } else if(b==1) {
            for(int n=3;n>=0;n--)
                form(c,SH_KITE,side*(6-n*7),6*(n%2?u:k),11-n,side>0?0:TAU/2,n%2?ICE:blue,DARK,1.5f,0);
            lens(c,side*6,6*k,3,3,0,ink);
        } else { // Floating jaws with hinged fangs.
            for(int j=-1;j<=1;j+=2) {
                float y=j*(8+3*k+4*p-4*h);
                shell(c,0,y,13,6,0,purple,DARK,2);
                for(int i=-1;i<=1;i+=2)form(c,SH_TRI,i*7,y-j*4,5,-j*TAU/4,ICE,DARK,1,0);
            }
            lens(c,0,0,4,4,0,hot);
        }
        break;
    default: break;
    }
}

static void brute(Canvas c,SvHead w,Gait g) {
    float lift=8*g.wind-5*g.strike, step=g.step;
    Col ink=col_hex(0x231d37),hot=danger(w),ice=col_hex(0x9cdeff);
    // Weight transfers from one foot to the other before the slam.
    for(int j=-1;j<=1;j+=2)
        shell(c,j*(10+2*g.swing),12-6*fmaxf(0,j*step),6,5,0,ink,ICE,1.3f);
    c=local(c,2*step,-lift*.6f-2*fabsf(step),1);
    switch(w) {
    case SV_RING: // A bronze drum on two feet, with a pair of mallets.
        for(int j=-1;j<=1;j+=2) {
            line(c,12*j,4,20*j,-7-2*lift+j*step*4,2,GOLD);
            shell(c,20*j,-7-2*lift+j*step*4,5,5,0,hot,DARK,1);
        }
        panel(c,-15,-11,30,23,3,col_hex(0x883e28),GOLD,2,0);
        shell(c,0,-10,15,5,0,ICE,GOLD,1.3f);
        for(int j=-1;j<=1;j+=2) lens(c,j*6,3,2.7f,4,0,GOLD);
        break;
    case SV_FOG: // Woolly mammoth.
        for(int j=-1;j<=1;j+=2)shell(c,13*j,0,8,11,j*.4f,ink,ice,1.7f);
        shell(c,0,-2,14,14,0,col_hex(0x44427d),ice,1.6f);
        for(int j=-1;j<=1;j+=2) {
            lens(c,j*6,-5,2.7f,3,0,GOLD);
            joint(c,7*j,4,16*j,9-lift,2.6f,ICE);
            form(c,SH_TRI,16*j,6-lift,4,-TAU/4,ICE,CLEAR,0,0);
        }
        joint(c,0,0,4*step,14-lift,4.5f,ice);
        break;
    case SV_CODE: // A tracked shredder with rotating teeth.
        panel(c,-20,6,40,11,5,DARK,ice,1.6f,0);
        for(int j=-2;j<=2;j++) lens(c,j*7+2*g.swing,11+step,2,2,0,ICE);
        panel(c,-16,-13,32,22,2,ink,hot,2,0);
        panel(c,-12,-9,24,6,1,hot,CLEAR,0,0);
        for(int i=-2;i<=2;i++)form(c,SH_TRI,i*5,4-lift*.4f,4,TAU/4+step,ICE,DARK,1,0);
        break;
    case SV_SUN: // Pufferfish with a retracting crown.
        for(int i=0;i<9;i++) {
            float a=TAU*i/9+.15f*step;
            form(c,SH_TRI,15*cosf(a),15*sinf(a),6+g.wind*5,a,GOLD,DARK,1.3f,0);
        }
        shell(c,0,0,16+3*g.wind,15,0,col_hex(0xad4280),GOLD,1.5f);
        for(int j=-1;j<=1;j+=2)lens(c,j*6,-4,4,5,0,DARK);
        shell(c,0,5,5,2+4*g.strike,0,ink,ICE,1);
        break;
    case SV_MULLET: // Filing cabinet with a jutting lower drawer.
        panel(c,-13,-18,26,31,1,ink,ICE,1.5f,0);
        for(int j=-1;j<=1;j+=2)lens(c,j*5,-12,3,3,0,GOLD);
        for(int i=0;i<2;i++) {
            float y=-6+i*9,open=i?g.strike*6:step*2;
            panel(c,-12-open,y,24+open*2,9,1,col_hex(0x7f89a6),DARK,1.6f,0);
            line(c,-4,y+4,4,y+4,1.2f,ICE);
        }
        break;
    case SV_PRISM: // Knuckle walker.
        for(int j=-1;j<=1;j+=2) {
            float y=7+j*step*5-lift;
            joint(c,6*j,-4,16*j,y,5,ink);
            for(int n=0;n<3;n++) lens(c,(12+n*4)*j,y+3,2.4f,5,0,PINK);
        }
        shell(c,0,-4,13,13,0,ink,PINK,1.7f);
        lens(c,0,-4,9,7,0,ice);
        lens(c,3*step,-4,3,6,0,DARK);
        break;
    default: break;
    }
}

static void artillery(Canvas c,const SvFoe *f,SvHead w,Gait g) {
    float a=atan2f(f->aim.y,f->aim.x),x=cosf(a),y=sinf(a);
    float v=g.wind,hit=g.strike,k=g.step;
    Col hot=danger(w),blue=col_hex(0x71dcff),ink=col_hex(0x22132f);
    c=local(c,-8*x*hit,-8*y*hit-3*g.swing,1+.12f*v);
    switch(w) {
    case SV_RING: // Strung bow. The arrow points down the locked sightline.
        for(int j=-1;j<=1;j+=2) {
            float u=-x*2-j*17*y,r=-y*2+j*17*x;
            line(c,12*x,12*y,u,r,2.5f,GOLD);
            line(c,-10*v*x,-10*v*y,u,r,1,ICE);
        }
        form(c,SH_KITE,x*(15-6*v),y*(15-6*v),8,a,hot,GOLD,1,0);
        break;
    case SV_FOG: // Snowball thrower.
        shell(c,0,6,12,11,0,ICE,ink,2);
        line(c,-10,3,12,3,2.7f,hot);
        for(int j=-1;j<=1;j+=2) line(c,j*7,6,15*x-j*4*y,15*y+j*4*x,2,blue);
        shell(c,16*x,16*y,5+4*v,5+4*v,0,ICE,blue,1.5f);
        break;
    case SV_CODE: // A three-blade security camera.
        for(int j=-1;j<=1;j++) {
            float q=a+TAU/3*j+k*.26f;
            panel(c,14*cosf(q)-5,14*sinf(q)-5,10,10,0,blue,DARK,2,0);
        }
        stroke(c,shape_at(c,SH_BOX,11*x,11*y,8,4,a,ink),hot,1.4f,0);
        break;
    case SV_SUN: // A conch with a widening trumpet.
        for(int i=0;i<6;i++) {
            float q=a+i*.85f;
            shell(c,10*cosf(q),10*sinf(q),8-i,8-i,0,PINK,ink,1.3f);
        }
        shell(c,17*x,17*y,5,9+4*v,a,ink,GOLD,2);
        break;
    case SV_MULLET: // Envelopes spool out of a printer.
        panel(c,-14,-8,28,20,3,ink,ICE,1.5f,0);
        panel(c,-9,-15-4*v,18,11,0,ICE,DARK,1,0);
        stroke(c,shape_at(c,SH_BOX,16*x,16*y,6,9,a,ICE),DARK,1.5f,0);
        break;
    case SV_PRISM: // Eyestalk.
        for(int i=0;i<4;i++)
            shell(c,-i*4*x+3*k,-i*4*y+4*i,7-i,7-i,0,ink,PINK,1);
        for(int j=-1;j<=1;j+=2) line(c,j*7,0,10*x-j*10*y,10*y+j*10*x,2,blue);
        break;
    default: break;
    }
    shell(c,0,0,8,8,0,ink,ICE,1.2f);
    lens(c,x*3,y*3,4,4,0,hot);
    lens(c,x*4,y*4,2,2,0,ICE);
    lens(c,x*17,y*17,2+v*2,2+v*2,0,hot);
}
// Secondary enemies keep their local anatomy. A runner reaches forward,
// a weaver banks into a turn and a clinger closes its grasp on contact.
static void flank(Canvas c,const SvFoe *f,SvHead w,Gait g) {
    float side=f->aim.x<0?-1:1, k=g.step,u=g.swing;
    float p=g.wind,hit=g.strike;
    Col hot=danger(w),blue=col_hex(0x6ae7ff),ink=col_hex(0x251535);
    if (f->kind==SV_DART) {
        c=local(c,side*(7*hit-5*p),6*p-3*hit,1);
        switch(w) {
        case SV_RING: // A wheel with a lance.
            shell(c,-6*side,2,13,13,0,ink,GOLD,2);
            line(c,-6*side+10*k,2+10*u,-6*side-10*k,2-10*u,2,GOLD);
            line(c,0,0,23*side,-2,2.7f,ICE);
            break;
        case SV_FOG:
            for(int j=-1;j<=1;j+=2) {
                joint(c,j*7,4,j*(11+6*k),10+u*j*4,3,ICE);
                form(c,SH_TRI,j*12,-7,8,-1.6f+j*.3f,ICE,DARK,1,0);
            }
            shell(c,0,0,17,9,0,blue,DARK,2);
            break;
        case SV_CODE:
            for(int j=-1;j<=1;j+=2)
                panel(c,-side*11-10,j*(6+u*3)-2,20,5,0,blue,DARK,1,0);
            form(c,SH_KITE,0,0,18,side>0?0:TAU/2,ink,hot,2,0);
            break;
        case SV_SUN:
            form(c,SH_TRI,-side*17,5*k,10,side>0?0:TAU/2,PINK,DARK,1,0);
            shell(c,0,0,20,8,0,blue,DARK,2);
            line(c,10*side,0,26*side,0,2,ICE);
            break;
        case SV_MULLET:
            panel(c,-18,-5,34,12,3,ICE,DARK,2,0);
            line(c,-14*side,-10+5*p,14*side,-4,4,hot);
            for(int j=-1;j<=1;j+=2)lens(c,j*9,8+j*k*3,5,4,0,ink);
            break;
        case SV_PRISM:
            for(int j=4;j>=0;j--)
                shell(c,side*(9-j*7),j*(j%2?k:u)*2,8,10-j,0,ink,j%2?PINK:blue,2);
            break;
        default: break;
        }
        lens(c,7*side,-1,6,5,0,DARK);
        lens(c,9*side,-1,3,3,0,GOLD);
    } else if (f->kind==SV_WEAVER) {
        c=local(c,6*g.swing,-5+3*k-5*p+8*hit,1);
        for(int j=-1;j<=1;j+=2) {
            float y=k*7;
            switch(w) {
            case SV_RING: shell(c,13*j,y,10,6,j*k,GOLD,ink,2); break;
            case SV_FOG: form(c,SH_KITE,11*j,y,15,j*(1.2f+k)-1.57f,ICE,ink,1.6f,0); break;
            case SV_CODE: panel(c,14*j-5,y-9,10,18,1,ink,blue,2,0); break;
            case SV_SUN: shell(c,10*j,y,8,14,j*(.9f+k*.6f),PINK,blue,1.5f); break;
            case SV_MULLET: form(c,SH_TRI,11*j,y,12,j*(1+k*.4f)-1.57f,ICE,DARK,1,0); break;
            case SV_PRISM: line(c,4*j,3,j*16,y-9,3,PINK); lens(c,j*16,y-9,5,5,0,blue); break;
            default: break;
            }
        }
        shell(c,0,0,8,11,0,ink,hot,1.7f);
        lens(c,0,-2,4,4,0,ICE);
    } else {
        float reach=10+p*7-hit*6;
        for(int j=-1;j<=1;j+=2) {
            float x=j*reach,y=10+hit*8+j*3*k;
            joint(c,7*j,0,x,y,3,hot);
            form(c,SH_TRI,x,y,5,-1.57f-j*.8f,ICE,DARK,1,0);
        }
        switch(w) {
        case SV_RING: ring(local(c,0,-5,1),10,5,GOLD,0,-1); break;
        case SV_FOG: form(c,SH_GEM,0,-4,13,k*.3f,blue,DARK,2,0); break;
        case SV_CODE: panel(c,-11,-13,22,17,0,ink,blue,2,0); break;
        case SV_SUN: shell(c,0,-5,14,10+2*u,0,PINK,DARK,2); break;
        case SV_MULLET: panel(c,-8,-16,16,22,4,ink,ICE,2,0); break;
        case SV_PRISM: form(c,SH_KITE,0,-5,15,-TAU/4,ink,PINK,2,0); break;
        default: break;
        }
        lens(c,0,-4,7,5,0,ink);
        for(int j=-1;j<=1;j+=2)lens(c,j*3,-4,1.7f,3,0,ICE);
    }
}

static void lieutenant(Canvas c,SvHead w,Gait g,float health) {
    Col hot=danger(w),ink=col_hex(0x271735),blue=col_hex(0x85dbff);
    float lift=g.wind*7-5*g.strike,step=g.step,breath=g.idle;
    Canvas top=local(c,0,-2*step+.8f*breath-lift*.4f,1);
    switch(w) {
    case SV_RING: // A peacock fans its five shot lanes.
        for(int i=-2;i<=2;i++) {
            float a=i*(.49f+.18f*g.wind)+step*.12f,x=19*sinf(a),y=-18*cosf(a);
            shell(top,x,y,5,10,a,ink,GOLD,1);
            lens(top,x,y,3,5,a,i%2?blue:hot);
        }
        shell(top,0,2,11,13,0,col_hex(0x3157b5),GOLD,1.2f);
        form(top,SH_TRI,0,6,5,TAU/4,GOLD,DARK,.7f,0);
        break;
    case SV_FOG: // Walrus with swinging flippers.
        for(int j=-1;j<=1;j+=2) shell(top,j*14,9+4*j*step,9,5,j*.4f,ink,blue,1.4f);
        shell(top,0,2,16,14,0,col_hex(0x6d78a1),blue,1.3f);
        for(int j=-1;j<=1;j+=2) {
            form(top,SH_TRI,7*j,11,7,TAU/4+j*.14f,ICE,ink,.8f,0);
            lens(top,j*5,4,6,5,0,ICE);
        }
        lens(top,0,1,4,2.5f,0,DARK);
        break;
    case SV_CODE: // A server on hydraulic legs.
        for(int j=-1;j<=1;j+=2) for(int n=0;n<3;n++) {
            float x=(14+5*n)*j,y=14-4*n+step*j*(n%2?3:-3);
            line(top,9*j,2,x,y-8,2,blue);
            line(top,x,y-8,x,y,2,hot);
        }
        panel(top,-13,-16,26,28,2,ink,blue,1.3f,0);
        for(int n=0;n<3;n++) line(top,-9,2+n*3,8,2+n*3,1,hot);
        break;
    case SV_SUN: // Sunset stingray.
        for(int n=1;n<6;n++)lens(top,n*step,n*3,3,3,0,hot);
        for(int j=-1;j<=1;j+=2) {
            form(top,SH_KITE,j*13,step*5-lift,15,j*(TAU/4+step*.4f)-TAU/4,PINK,ink,1.5f,0);
            line(top,3*j,2,j*16,-4+step*6-lift,1,GOLD);
        }
        shell(top,0,0,10,12,0,ink,PINK,1.5f);
        break;
    case SV_MULLET: // A desk phone with a bouncing receiver.
        panel(top,-17,-8,34,21,4,ink,ICE,1.5f,0);
        line(top,-16,-14-lift,16,-14-lift,3.5f,hot);
        for(int j=-1;j<=1;j+=2) shell(top,j*16,-11-lift+j*step*2,5,6,0,hot,DARK,1);
        for(int i=-1;i<=1;i++) for(int j=0;j<2;j++)lens(top,i*6,j*4+4,1.7f,1.2f,0,ICE);
        break;
    case SV_PRISM: // Five blinking eyes on separate stalks.
        for(int i=-2;i<=2;i++) {
            float x=i*10,y=-12+abs(i)*5+i*step*2-lift;
            joint(top,0,8,x,y,2,PINK);
            shell(top,x,y,5,6,0,ICE,ink,1);
            lens(top,x,y,2,4+breath,0,hot);
        }
        shell(top,0,8,12,6,0,ink,blue,1);
        break;
    default: break;
    }
    if (w!=SV_PRISM) for(int j=-1;j<=1;j+=2) {
        lens(top,j*5,-4,3.5f,4,0,DARK);
        lens(top,j*5,-4,2,2.7f,0,hot);
    }
    glow(top,0,4,10+lift,col_a(hot,.31f+.13f*breath));
    panel(c,-24,-40,48,8,2,DARK,hot,1,0);
    bar(c,-22,-38.5f,44,5,health,hot);
}
// The wind-up locks the target. Keep the guardian's center over its contact
// disc while its limbs rear, strike the floor, then return to the walk.
static void guardian(Canvas c,SvHead w,Gait g) {
    float k=g.step,b=g.idle,up=g.slam?10*g.wind-5*g.strike:0;
    float call=g.slam?0:g.wind+g.strike;
    Col hot=danger(w),ink=col_hex(0x1c1530),blue=col_hex(0x69ccff),plum=col_hex(0x55365e);
    Canvas h=local(c,1.8f*k,.9f*b-.46f*up,1+.055f*call);
    switch(w) {
    case SV_RING: // Loose Ribbon, a crowned bird trailing long silk streamers.
        for(int j=-1;j<=1;j+=2) {
            for(int i=0;i<5;i++) {
                float y=-6+i*4-up+k*j*5;
                shell(c,j*(18-i*1.7f),y,9,3.6f,j*(.55f-.13f*i),i%2?plum:ink,GOLD,.65f);
            }
            joint(c,j*5,7,j*(8+k*2),16+j*k*2,2.4f,GOLD);
            form(h,SH_KITE,j*6,-13,10,-1.57f+j*(.51f+call*.5f),hot,GOLD,.65f,0);
        }
        shell(h,0,0,14,15,0,col_hex(0x482861),GOLD,.85f);
        for(int j=-1;j<=1;j+=2) {
            shell(h,6*j,-2,6,7,j*.35f,ink,GOLD,.7f);
            lens(h,5*j,-2,2.7f,4,0,ICE);
        }
        form(h,SH_TRI,0,6+call*2,6,TAU/4,GOLD,ink,.65f,0);
        break;
    case SV_FOG: // The Curtain, white bear with a mane of ice.
        for(int j=-1;j<=1;j+=2) {
            for(int n=0;n<4;n++)form(c,SH_KITE,j*(9+3*n),-10+3*n,11,-1.57f+j*(n*.31f+.33f*call),blue,ICE,.6f,0);
            Canvas paw=local(c,j*15,11-up-5*fmaxf(0,k*j),1);
            shell(paw,0,0,8,9,0,blue,ink,.85f);
            for(int n=-1;n<=1;n++) form(paw,SH_TRI,n*4,8,2.5f,1.57f,ICE,ink,.45f,0);
            shell(h,10*j,-12,5,5,0,ink,ICE,1.2f);
        }
        shell(h,0,0,15,14,0,ICE,blue,.72f);
        for(int j=-1;j<=1;j+=2)lens(h,6*j,-3,3.6f,1.6f,-j*.4f,ink);
        shell(h,0,6,8,5+call*3,0,blue,ink,.63f);
        lens(h,0,3,4,2.4f,0,ink);
        break;
    case SV_CODE: // Firewall, a hydraulic rack with a scanning aperture.
        for(int j=-1;j<=1;j+=2) {
            float y=9-up-4*fmaxf(0,k*j);
            joint(c,j*9,-5,j*20,y,4,blue);
            panel(c,j*19-5,y-5,10,13,2,ink,hot,.9f,0);
            for(int n=0;n<3;n++)line(c,j*19-3,y+n*2,j*19+3,y+n*2,.47f,hot);
        }
        panel(h,-15,-15,30,29,3,ink,blue,.8f,0);
        for(int i=-2;i<=2;i++) line(h,-12,i*5,12,i*5,.36f,plum);
        shell(h,0,-2,12,8+3*call,0,plum,hot,.9f);
        lens(h,4*g.swing,-2,4+call,6,0,hot);
        lens(h,4*g.swing,-2,1.3f,4,0,ICE);
        for(int i=-4;i<=4;i++)line(h,i*2.7f,10,i*2.7f,12,.52f,blue);
        break;
    case SV_SUN: // Moonset, an octopus eclipsing the striped sun.
        shell(h,0,-4,17,17,0,hot,GOLD,.8f);
        for(int n=0;n<4;n++) line(h,-15,n*3,15,n*3,1,ink);
        for(int j=-1;j<=1;j+=2) for(int i=0;i<4;i++) {
            float x=j*(5+5*i),y=15-i*3-up+j*4*(i%2?k:g.swing);
            joint(c,3*j,4,x,y,3,PINK);
            joint(c,x,y,x+j*3,y-4,2,blue);
        }
        shell(h,0,1,13,13,0,plum,PINK,.85f);
        for(int j=-1;j<=1;j+=2) shell(h,5*j,-1,3,4,0,ICE,ink,1);
        shell(h,0,6,4,2+3*call,0,ink,hot,.7f);
        break;
    case SV_MULLET: // Reply All, an angry copier feeding paper into the room.
        for(int j=-1;j<=1;j+=2) {
            panel(c,j*11-6,10+4*j*k,12,9,2,ink,ICE,.75f,0);
            panel(c,j*19-4,-6-up+j*4*k,8,17,2,plum,hot,.8f,0);
        }
        panel(h,-11,-17-call*6,22,14,0,ICE,ink,.8f,0);
        for(int i=0;i<3;i++)line(h,-8,i*2-15-call*6,5,i*2-15-call*6,.4f,ink);
        panel(h,-16,-10,32,23,2,col_hex(0x676786),ICE,.7f,0);
        panel(h,-13,-7,26,9,1,ink,CLEAR,0,0);
        for(int j=-1;j<=1;j+=2) line(h,3*j,-2,9*j,-5,1.2f,hot);
        panel(h,-12,5,24,6,1,ink,ICE,.5f,0);
        panel(h,-9,8,18,4+8*call,0,ICE,ink,.45f,0);
        break;
    case SV_PRISM: // No Signal, many hands around a single moving eye.
        for(int j=-1;j<=1;j+=2) for(int i=-1;i<=1;i++) {
            float x=j*(19-abs(i)*3),y=i*12-up+4*j*(i?k:g.swing);
            joint(c,0,0,x,y,3,plum);
            for(int n=-1;n<=1;n++)joint(c,x,y,x+j*5,y+4*n,1.3f,n?PINK:blue);
        }
        shell(h,0,0,16,16,0,ink,hot,.7f);
        for(int i=-2;i<=2;i++) line(h,-13,i*4,13,i*4,.6f,plum);
        shell(h,0,0,15,8+call*4,0,ICE,PINK,.82f);
        lens(h,k*4,0,6,7,0,blue);
        lens(h,k*4,0,2,6,0,DARK);
        break;
    default: break;
    }
}

static void enemy(Canvas c,const SvFoe *f,SvHead w,const Survivors *s,float t) {
    Gait g=s?gait(f,s,t==0):(Gait){0};
    bool big=f->kind==SV_BOSS, tank=f->kind==SV_TANK;
    c.k*=f->radius/16;
    if (f->kind==SV_ORBIT || f->kind==SV_WEAVER) c.k*=1.26f;
    if (f->kind==SV_MINI) c.k*=1.12f;
    lens(c,1,10,16,8,0,col(0,0,.04f,.55f));
    float born=t>0?f->birth/18.f:0, hit=t>0?f->hurt/13.f:0;
    float recoil=(big?.55f:tank?1.5f:3)*hit;
    c=local(c,-f->aim.x*recoil,5*born-f->aim.y*recoil,1-.68f*born-.042f*recoil);
    if (f->kind==SV_MINI) {
        if (w==SV_CATS) queen_bee(c,f,g);
        else if (w==SV_FIRE) claw_crab(c,f,w,g);
        else lieutenant(c,w,g,f->hp/f->maxhp);
    } else if (w==SV_FIRE || w==SV_CATS) pack(c,f,w,g);
    else if (big) guardian(c,w,g);
    else if (tank) brute(c,w,g);
    else if (f->kind==SV_MITE) shoal(c,f,w,g);
    else if (f->kind==SV_ORBIT) artillery(c,f,w,g);
    else flank(c,f,w,g);
    if (f->slow) line(c,-8,12,8,12,1.7f,col_hex(0x97edff));
    if (f->hurt && !big) {
        float q=f->hurt/13.f;
        form(c,SH_OVAL,0,0,8,0,col_a(ICE,.42f*q),CLEAR,0,0);
    }
    if (f->hold) { line(c,-3,-6,-3,6,2,ICE); line(c,3,-6,3,6,2,ICE); }
    if (f->mark) {
        char str[2]={(char)f->mark,0};
        label(c,FONT_MONO_BOLD,14,str,0,-33,AL_CENTER,MINT,0);
    }
}

static void warning(Canvas c,SvPoint dir,float distance,float progress,Col color) {
    float a=atan2f(dir.y,dir.x);
    Canvas mid=local(c,dir.x*distance*.5f,dir.y*distance*.5f,1);
    stroke(mid,shape_at(mid,SH_BOX,0,0,distance*.5f,16,a,col_a(DARK,.7f)),col_a(color,.75f),1.3f,0);
    for (int j=0;j<12;j++) {
        float u=(j+.5f)/12;
        float x=u*distance*dir.x,y=u*distance*dir.y;
        line(c,x-10*dir.y-5*dir.x,y+10*dir.x-5*dir.y,x+10*dir.y+5*dir.x,y-10*dir.x+5*dir.y,
             2,col_a(color,u<progress?.95f:.38f));
    }
    form(c,SH_KITE,dir.x*distance*progress,dir.y*distance*progress,13,a,color,DARK,1,0);
}

// Reuse each world's confetti for both the choice screen and the Stash.
static void confetti(Canvas c,SvHead world,float a,Col color) {
    float x=cosf(a),y=sinf(a);
    switch(world) {
    case SV_FIRE:
        form(c,SH_KITE,0,0,11,a,color,CLEAR,0,0);
        line(c,-4*x,-4*y,5*x,5*y,1.7f,col_a(ICE,color.a*.8f));
        break;
    case SV_FOG:
        for(int k=0;k<3;k++) {
            float angle=a+k*TAU/6;
            line(c,-9*cosf(angle),-9*sinf(angle),9*cosf(angle),9*sinf(angle),1.6f,color);
        }
        break;
    case SV_CODE:
        for(int k=0;k<3;k++) panel(c,-3,-10*k,6,8,0,col_a(color,color.a/(k+1)),CLEAR,0,0);
        break;
    case SV_MULLET:
        stroke(c,shape_at(c,SH_BOX,0,0,7,9,a,color),CLEAR,0,0);
        for(int j=-1;j<=1;j+=2)line(c,-4*x-j*2*y,-4*y+j*2*x,4*x-j*2*y,4*y+j*2*x,1,col_a(DARK,color.a));
        break;
    case SV_CATS:
        form(c,SH_CIRCLE,0,0,10,0,DARK,color,1.65f,0);
        form(c,SH_CIRCLE,0,0,4,0,color,CLEAR,0,0);
        line(c,x*6,y*6,x*9,y*9,1.4f,col_a(ICE,color.a));
        break;
    case SV_SUN:
        lens(c,0,0,10,4.6f,a,color);
        line(c,-7*x,-7*y,4*x,4*y,.9f,col_a(ICE,.6f*color.a));
        break;
    case SV_RING: form(c,SH_GEM,0,0,8,a,color,col_a(ICE,color.a),1,0); break;
    case SV_PRISM: form(c,SH_DIAMOND,0,0,10,a,color,CLEAR,0,0); break;
    default: break;
    }
}
static void rain(Canvas c,const Survivors *s,float time,bool full) {
    SvHead world=s->world;
    Rng rng;
    rng_seed(&rng,5547);
    float w=gfx_w(c.g)/c.k,h=gfx_h(c.g)/c.k;
    int total=full?470:238;
    panel(c,-w/2,-h/2,w,h,0,col_a(DARK,.73f),CLEAR,0,0);
    float burst=time>0?s->picking/120.f:2;
    float row=108*(s->select-(s->choices-1)*.5f)+5;
    for(int j=0;j<total;j++) {
        float depth=j/(float)total,rate=125+depth*366;
        float side=j%2?1:-1,seed=rng_range(&rng,0,TAU);
        float x=side*rng_range(&rng,j%3?405:0,w*.5f+20)+32*sinf(time*1.8f+seed);
        float y=fmodf(rng_range(&rng,0,h+64)+time*rate,h+64)-h*.5f-32;
        float scale=.34f+1.32f*depth;
        if(j<48 && burst<1.2f) {
            // A spray escapes the panel edges as the cards arrive.
            x=side*(352+burst*(180+30*seed));
            y=row+(seed-3)*126*burst+185*burst*burst;
            scale=1.25f-.6f*burst;
        }
        if (time>0) {
            float push=clampf(1-fabsf(y-row)/156,0,1)*s->nudge/50.f;
            x+=side*push*84;
            y+=push*(y-row)*.63f;
        }
        // The card faces are opaque. Keep the gutters, border and all exposed rain.
        float margin=22*scale+6;
        if(fabsf(x)>w*.5f+margin || fabsf(y)>h*.5f+margin) continue;
        float rowY=y+54*s->choices-11;
        if(fabsf(x)<359-margin && rowY>=0 && rowY<108*s->choices &&
           fabsf(fmodf(rowY,108)-48)<48-margin) continue;
        Col color=world==SV_RING?spectrum(j):col_hex(j%3?worlds[world].color:worlds[world].secondary);
        if (!(j%7)) color=ICE;
        color.a=(.44f+.56f*depth)*(fabsf(x)<420 && fabsf(y)<303?.17f:1);
        confetti(local(c,x,y,scale),world,seed+time*(.7f+depth*2),color);
    }
}

// Search clues follow the number of clears. The container belongs to the current arena.
static const char *const clue[]={
    "Sorry. Bruddy is on another Deck.",
    "Also not this Deck.",
    "You just missed him. The chair's still warm.",
    "He left a note. It says \"back in five.\" It isn't dated.",
    "Somebody's here. He's looking for Bruddy too.",
    "He was never on this one. We should have said.",
    "One Deck left. He has to be on it."
};

static void note(Canvas p) {
    panel(p,-70,-35,140,70,5,col_hex(0xffdf93),col_hex(0xb27045),2,0);
    panel(p,42,18,24,15,4,col_hex(0xe6a65e),CLEAR,0,0);
    label(p,FONT_UI_BOLD,19,"back in five",0,-13,AL_CENTER,col_hex(0x44243c),0);
}

static void search_prop(Canvas p,SvHead w,int stage,float open) {
    Col a=col_hex(worlds[w].color), b=col_hex(worlds[w].secondary);
    Col trim=col_mix(DARK,a,.49f);
    // The lid swings up from the same hinge on all eight props.
    lens(p,4,82,150,14,0,col_hex(0x060910));
    panel(p,-115,-63,230,143,11,trim,a,3,0);
    panel(p,-101,-52,202,111,8,col_hex(0x070910),col_a(b,.71f),2,0);
    switch(w) {
    case SV_RING:
        panel(p,-112,-86,102,26,8,a,CLEAR,0,0);
        for(int i=0;i<7;i++) line(p,-91+i*27,67,-66+i*27,67,2,spectrum(i));
        break;
    case SV_FIRE:
        for(int j=-1;j<=1;j+=2) for(int i=-2;i<=2;i++)
            form(p,SH_GEM,112*j,8+i*28,15,.47f,col_hex(0x963d37),b,2,0);
        for(int i=-4;i<=4;i++) line(p,18*i,62,18*i,74,3,b);
        break;
    case SV_FOG:
        for(int i=-4;i<=4;i++) form(p,SH_KITE,i*25,-59,12+abs(i)*2,-TAU/4,b,ICE,1,0);
        for(int j=-1;j<=1;j+=2) lens(p,111*j,27,17,49,-j*.23f,trim);
        break;
    case SV_CODE:
        for(int j=0;j<3;j++) form(p,SH_OVAL,-88+j*15,-58,5,0,spectrum(j+1),CLEAR,0,0);
        for(int j=0;j<10;j++) line(p,j*19-89,69,j*19-79,69,2,a);
        break;
    case SV_SUN:
        for(int j=-1;j<=1;j+=2) {
            panel(p,j*134-21,-58,42,134,5,trim,b,2,0);
            for(int i=-3;i<=3;i++) line(p,j*134-13,10+i*14,j*134+13,10+i*14,2,b);
        }
        break;
    case SV_CATS:
        for(int j=-1;j<=1;j+=2) {
            form(p,SH_TRI,j*88,-70,39,-TAU/4+j*.2f,trim,a,3,0);
            form(p,SH_TRI,j*88,-70,19,-TAU/4+j*.2f,b,CLEAR,0,0);
        }
        break;
    case SV_MULLET:
        panel(p,-36,-86,72,25,7,CLEAR,ICE,6,0);
        for(int j=-1;j<=1;j+=2) panel(p,j*76-12,52,24,24,3,b,DARK,2,0);
        break;
    case SV_PRISM:
        for(int j=-1;j<=1;j+=2) line(p,0,-64,64*j,-116,4,j>0?b:a);
        for(int j=0;j<7;j++) panel(p,j*28-97,63,27,11,1,spectrum(j),CLEAR,0,0);
        break;
    default: break;
    }
    if(stage==2) {
        icon(local(p,0,14,2.4f),SV_CHAIR,col_hex(0xf49b65));
        for(int i=0;i<3;i++) line(p,15*i-18,-29,15*i-13,-42,1.7f,GOLD);
    } else if(stage==3) note(local(p,0,6,1));
    else if(stage==4) {
        // A small, many-legged searcher with a field glass.
        for(int i=-2;i<=2;i++) line(p,i*12,22,i*16,40,4,MINT);
        lens(p,0,10,39,24,0,col_hex(0x198989));
        for(int j=-1;j<=1;j+=2) {
            line(p,j*11,4,j*17,-19,4,MINT);
            lens(p,j*17,-17,9,10,0,GOLD);
            lens(p,j*17-3,-16,4,6,0,DARK);
        }
        ring(local(p,-46,-8,1),22,5,ICE,0,-1);
        line(p,-31,9,-16,26,4,ICE);
    }
    float high=113*cosf(open*2.08f);
    panel(p,-102,-52+fminf(0,high),204,fabsf(high)+4,5,trim,a,2,0);
    float y=-52+high*.5f;
    line(p,-22,y,22,y,3,ICE);
    for(int j=-1;j<=1;j+=2) line(p,j*84,-52,j*66,-52,3,b);
}

static void search(Canvas c,const Survivors *s,bool calm) {
    int ticks=s->gates?s->gates:s->ending;
    float t=calm?1.53f:ticks/120.f;
    float opening=smooth01((t-.16f)/.48f);
    float look=smooth01(t/.36f)*(1-smooth01((t-1.08f)/.22f));
    float shrug=smooth01((t-1.22f)/.24f)*(1-.33f*smooth01((t-1.65f)/.14f));
    Col accent=col_hex(worlds[s->world].color);
    panel(c,-488,-240,976,480,29,col_a(DARK,.97f),accent,2.4f,4);
    char buf[96];
    snprintf(buf,sizeof buf,"%s cleared   ·   +%d points",worlds[s->world].name,750+50*s->stage);
    text(c,0,-208,19,buf,MINT);
    search_prop(local(c,104,-6,1),s->world,s->stage,opening);
    sv_actor(c.g,c.x-134*c.k,c.y-15*c.k,46*c.k,
             (SvPose){.time=t,.dx=1-shrug,.dy=.35f*look,.search=look,.shrug=shrug,.calm=calm});
    if (s->stage<7) label(c,FONT_UI_BOLD,27,clue[s->stage],0,115,AL_CENTER,ICE,0);
    else label(c,FONT_DISPLAY,31,"All eight cleared",0,115,AL_CENTER,ICE,0);
    text(c,0,187,15,"Space  /  South   Skip",MUTED);
}

static void road_case(Canvas c,SvHead world,float age,Col tint) {
    Col steel=col_hex(0xa8b8ca),shell=col_hex(0x24243b);
    float open=smooth01((age-SV_BURST)/33);
    lens(c,0,20,39,6,0,col(0,0,0,.7f));
    panel(c,-34,-6,68,27,4,shell,steel,2,0);
    Canvas lid=local(c,0,-open*15,1);
    panel(lid,-11,-27,22,8,3,DARK,steel,2,0);
    panel(lid,-34,-21,68,16,4,shell,steel,2,0);
    for(int j=-1;j<=1;j+=2) {
        panel(lid,j*29-4,-20,8,7,1,steel,DARK,.7f,0);
        panel(c,j*29-4,13,8,7,1,steel,DARK,.7f,0);
        line(c,j*26,8,j*21,13,.7f,steel);
        float lift=smooth01((age-(j<0?SV_LEFT_LATCH:SV_RIGHT_LATCH))/15);
        panel(lid,j*21-3,-10-lift*6,6,11,1,GOLD,DARK,1,0);
        if(lift>0) glow(c,j*21,-6,15,col_a(tint,lift));
    }
    if(age>SV_LEFT_LATCH) {
        panel(c,-32,-6-open*15,64,1+open*15,0,DARK,tint,1,0);
        for(int i=-3;i<=3;i++) {
            line(c,i*8,-6,i*10,-6-open*14,2.3f,col_a(tint,.6f));
            glow(c,i*8,-7,14,ICE);
        }
        line(c,-30,-6,30,-6,2,ICE);
        glow(c,0,-6,53,col_a(tint,.6f));
    }
    for(int j=-1;j<=1;j++) {
        Canvas sticker=local(c,12*j,7+j,1);
        form(sticker,j?SH_BOX:SH_CIRCLE,0,0,6,-j*.32f,DARK,ICE,.8f,0);
        confetti(local(sticker,0,world==SV_CODE?3:0,.43f),world,.3f*j,
                 j?col_hex(worlds[world].color):GOLD);
    }
    line(lid,-12,-14,-6,-17,.6f,steel);
    line(lid,-10,-12,-6,-14,.6f,steel);
}

static void fusion_badge(Canvas c,int id,bool found) {
    Col tint=found?fused_color(id):col_hex(0x43506c);
    form(c,SH_HEX,0,0,29,0,DARK,tint,2,found?3:0);
    if(found) {
        icon(local(c,0,0,.86f),sv_recipes[id].second,tint);
        form(c,SH_DIAMOND,15,-14,7,0,tint,ICE,1,0);
    } else form(c,SH_GEM,0,0,15,id*.44f,tint,CLEAR,0,0);
}

void sv_gallery(Gfx *g,float x,float y,float u,int known) {
    Canvas c={g,x,y,u};
    panel(c,-193,-274,386,548,22,DARK,MINT,2,3);
    label(c,FONT_DISPLAY,32,"Fusions",0,-254,AL_CENTER,ICE,0);
    for(int i=0;i<SV_FUSIONS;i++) {
        bool found=known&(1<<i);
        float row=-181+i*48;
        fusion_badge(local(c,-142,row,.65f),i,found);
        label(c,FONT_UI_BOLD,19,found?sv_recipes[i].name:"Not yet.",-99,row-12,AL_LEFT,
              found?fused_color(i):MUTED,0);
    }
}

static void fusion_show(Canvas c,const Survivors *s,float age,bool calm) {
    int id=s->reveal-1;
    const SvRecipe *r=sv_recipes+id;
    Col ink=fused_color(id);
    if(age<SV_BURST) return;
    if(age<SV_MERGE) {
        float q=smooth01((age-SV_BURST)/(SV_MERGE-SV_BURST));
        for(int j=-1;j<=1;j+=2) {
            float a=q*TAU*1.65f;
            Canvas tile=local(c,j*250*(1-q)*cosf(a),110+j*110*(1-q)*sinf(a),1.65f);
            glow(tile,0,0,69,ink);
            form(tile,SH_HEX,0,0,35,0,DARK,ink,2,3);
            icon(tile,j<0?r->first:r->second,ink);
        }
        return;
    }
    float q=clampf((age-SV_MERGE)/(SV_FINALE-SV_MERGE),0,1);
    if(!calm && q<1) {
        glow(c,0,80,310,col_a(ICE,1-smooth01(q*3)));
        SvPoint d=sv_mul(sv_axis(q*TAU),275);
        if(id==SV_SUN) d=(SvPoint){610,0};
        if(id==SV_CODE || id==SV_CATS || id==SV_FOG || id==SV_PRISM) d=(SvPoint){318,-150};
        combined_art(local(c,id==SV_SUN?-305:0,96,1),id,d,id==SV_SUN?1:244,q);
    }
    fusion_badge(local(c,0,64,1.48f),id,true);
    panel(c,-373,127,746,116,18,DARK,ink,2,4);
    label(c,FONT_DISPLAY,37,r->name,0,139,AL_CENTER,ink,0);
    text(c,0,195,19,r->line,ICE);
}

static void supply_icon(Canvas c,SvPower type);
static const char *const power_name[]={"MAGNET","HEART   +32","SEND","DOUBLE SPEED","FREEZE"};
static void treasure_panel(Canvas c,const Survivors *s,bool calm,bool full) {
    if(s->options) {
        panel(c,-432,-211,864,422,28,DARK,GOLD,2,4);
        label(c,FONT_DISPLAY,38,"Bruddy's Stash",0,-184,AL_CENTER,GOLD,0);
        for(int i=0;i<s->options;i++) {
            int id=s->option[i];
            Canvas tile=local(c,(i-.5f)*406,0,1);
            panel(tile,-190,-102,380,212,16,col_hex(0x161c32),s->option_sel==i?ICE:MUTED,s->option_sel==i?4:1,2);
            fusion_badge(local(tile,0,-50,1.12f),id,true);
            text(tile,0,5,25,sv_recipes[id].name,fused_color(id));
            text(tile,0,52,16,id==SV_TETHER?"Tent Pole + Hacky Sack":sv_moves[s->head],ICE);
        }
        text(c,0,142,19,"←  →   Choose       Space / South   Fuse",ICE);
        return;
    }
    int n=s->prizes,last=s->reveal?SV_FINALE:sv_land(n,n-1);
    float age=calm?last+48:s->opening,drop=smooth01(age/42);
    Col tint=s->reveal?fused_color(s->reveal-1):n==1?GOLD:n==2?MINT:PINK,deck=col_hex(worlds[s->world].color);
    float width=gfx_w(c.g)/c.k,height=gfx_h(c.g)/c.k;
    panel(c,-width/2,-height/2,width,height,0,col_a(DARK,.48f+.41f*drop),CLEAR,0,0);
    float burst=smooth01((age-SV_BURST)/32);
    float kick=calm?0:1-smooth01((age-SV_BURST)/32);
    if(age>=SV_BURST) c=local(c,6*kick*sinf(age*.42f),12*kick*cosf(age*.37f),1);
    if(full) glow(c,0,-92,358,col_a(tint,.27f+burst*.25f));
    for(int j=0;j<32;j++) {
        float a=j*TAU/32+(calm?0:age*.0017f);
        Col ray=(s->reveal || n==3)?spectrum(j):j%2?deck:tint;
        line(c,0,-84,740*cosf(a),-84+740*sinf(a),4+10*burst,col_a(ray,.06f+.09f*burst));
    }
    if(age>=SV_BURST) for(int i=0;i<(full?590:232);i++) {
        float q=calm?(i%103)/103.f:fmodf((age-SV_BURST)/(126+i%131),1);
        float x=(i%2?1:-1)*q*(235+(i*137)%870);
        float y=-132-(790+(i*213)%1040)*q+1930*q*q;
        if(fabsf(x)>width/2+64 || fabsf(y)>height/2+64) continue;
        Col color=(s->reveal || n==3)?spectrum(i):i%3?deck:tint;
        confetti(local(c,x,y,.53f+(i%15)*.135f),s->world,q*8+i,col_a(color,1-q*.6f));
    }
    float shake=calm?0:5*sinf(age*.41f)*drop*(1-burst);
    road_case(local(c,shake,-112-(1-drop)*580,4.9f),s->world,age,col_mix(deck,tint,.5f));
    sv_actor(c.g,c.x+319*c.k,c.y-(102+(calm?0:burst*38*fabsf(sinf(age*.044f))))*c.k,
             69*c.k,(SvPose){.dx=-1,.time=age/120,.cheer=burst,.calm=calm});
    panel(c,-207,-390,414,64,16,col_a(DARK,.88f),CLEAR,0,0);
    label(c,FONT_DISPLAY,50,"Bruddy's Stash",0,-384,AL_CENTER,ICE,0);
    if(age>=last) text(c,0,273,23,s->reveal?"These go together.":n==3?"He left all of it.":"He left this for you.",tint);
    if(s->reveal) {
        fusion_show(c,s,age,calm);
        text(c,0,308,18,age<last?"Space / South   Reveal":"Space / South   Continue",ICE);
        return;
    }
    int landed=0;
    if(age>=SV_BURST) for(int i=0;i<n;i++) {
        int remaining=sv_land(n,i)-(int)age;
        bool done=remaining<=0;
        if(done) landed++;
        float hit=done?1-smooth01(-remaining/32.f):0;
        Canvas tile=local(c,(i-(n-1)*.5f)*365,138,1.4f+.13f*hit);
        Col edge=n==3?spectrum(2*i):tint;
        panel(tile,-114,-82,228,166,14,col_hex(0x171934),edge,done?3:1,hit*12);
        int id=s->prize[i];
        if(!done) {
            float step=remaining/14.f;
            for(int j=-1;j<=1;j++) {
                float y=(j+step-floorf(step))*65;
                if(fabsf(y)>65)continue;
                icon(local(tile,0,y,1.36f-fabsf(y)*.015f),((int)step+3*i+1-j)%SV_SOUL,edge);
            }
            continue;
        }
        if(id==-2) {
            supply_icon(local(tile,0,-34,1.45f),s->prize_rank[i]);
            text(tile,0,8,19,power_name[s->prize_rank[i]],ICE);
            continue;
        }
        icon(local(tile,0,-38,1.28f),id<0?SV_REGEN:id,edge);
        text(tile,0,2,21,id<0?"Max health":id==SV_HEAD?sv_moves[s->head]:sv_cards[id].title,ICE);
        char rank[48]; snprintf(rank,sizeof rank,id<0?"%d HP":"Rank %d",s->prize_rank[i]);
        text(tile,0,38,20,rank,edge);
    }
    char count[32]; snprintf(count,sizeof count,"%d / %d",landed,n);
    if(age>=last) text(c,274,277,21,count,tint);
    text(c,0,328,17,age<last?"Space / South   Reveal":"Space / South   Continue",ICE);
}

static void supply_icon(Canvas c,SvPower type) {
    Col blue=col_hex(0x76dcff);
    switch(type) {
    case SV_MAGNET:
        for(int j=-1;j<=1;j+=2) {
            line(c,j*10,-9,j*10,5,4.8f,PINK);
            line(c,j*10,5,j*5,11,4.8f,PINK);
            line(c,j*10,-12,j*10,-8,4.8f,ICE);
        }
        line(c,-5,11,5,11,4.8f,PINK);
        break;
    case SV_HEART:
        for(int j=-1;j<=1;j+=2) line(c,j*7,-6,0,5,7.6f,MINT);
        form(c,SH_TRI,0,6,10,TAU/4,MINT,CLEAR,0,0);
        line(c,-5,0,5,0,1.8f,DARK);
        line(c,0,-5,0,5,1.8f,DARK);
        break;
    case SV_SEND:
        form(c,SH_KITE,0,0,17,-.75f,ICE,blue,2,0);
        line(c,-6,7,6,-6,1.3f,col_hex(0x5c48cb));
        break;
    case SV_RUSH:
        for(int j=0;j<2;j++) for(int k=-1;k<=1;k+=2)
            line(c,-12+j*12,k*11,-3+j*12,0,3.4f,GOLD);
        break;
    case SV_FREEZE:
        for(int j=0;j<6;j++) {
            float a=j*TAU/6,x=cosf(a),y=sinf(a);
            line(c,0,0,x*15,y*15,2.1f,blue);
            for(int k=-1;k<=1;k+=2)
                line(c,8*x,8*y,12*x-k*4*y,12*y+k*4*x,1.4f,ICE);
        }
        break;
    default: break;
    }
}
static void prop(Canvas c,SvHead w) {
    Col edge=col_hex(worlds[w].secondary),body=col_mix(DARK,edge,.23f);
    lens(c,0,14,25,7,0,col(0,0,0,.7f));
    if (w==SV_FOG || w==SV_PRISM) {
        form(c,SH_GEM,0,0,23,.1f,body,edge,3,0);
        for(int j=-1;j<=1;j+=2) line(c,j*7,-15,0,0,2,ICE);
    } else if (w==SV_FIRE || w==SV_SUN) {
        panel(c,-17,-20,34,40,6,body,edge,2,0);
        for(int j=-1;j<=1;j+=2)line(c,-17,j*13,17,j*13,3,edge);
        shell(c,0,-19,16,5,0,DARK,edge,2);
    } else {
        panel(c,-21,-17,42,34,3,body,edge,2,0);
        if (w==SV_CATS) {
            for(int j=-1;j<=1;j+=2)shell(c,8*j,-20,10,5,j*.47f,body,edge,2);
            line(c,0,-17,0,15,4,edge);
        } else if(w==SV_MULLET) panel(c,-11,-21,22,8,2,DARK,edge,2,0);
        else if(w==SV_CODE) for(int i=-1;i<=1;i++) line(c,-16,i*9,16,i*9,2,edge);
        else for(int j=-1;j<=1;j+=2)line(c,-17,j*14,17,-j*14,2,edge);
    }
    form(c,SH_BOX,0,0,10,0,DARK,GOLD,1.5f,0);
    line(c,-4,0,4,0,2,GOLD); line(c,0,-4,0,4,2,GOLD);
}

static Col kit_color(const Survivors *s,int id);
static void draw(void *state,Gfx *g,Rect r,const DrawCtx *dc) {
    Survivors *s=state;
    bool small=dc->preview, full=dc->detail>.75f && !small;
    bool calm=dc->reduce_motion || s->world==SV_MULLET;
    // A self-playing exhibit in a tall half-screen tile keeps at least 1000 units of
    // width around Little Bro and fills the height instead of letterboxing a thin strip.
    float k=small?r.w/405:fminf(r.w/(dc->exhibit?1000:1512),r.h/758);
    float t=calm?0:s->clock/120.f;
    float w=fminf(r.w,1540*k),h=fminf(r.h,790*k);
    Canvas c={g,r.x+r.w*.5f,r.y+r.h*.5f,k}, map=local(c,-s->pos.x,-s->pos.y,1);
    Col theme=col_hex(worlds[s->world].color);
    if (!small) gfx_box(g,c.x-w/2-3,c.y-h/2-3,w+6,h+6,5,DARK,col_a(theme,.68f),1.7f*k,4*k);
    gfx_clip(g,c.x-w*.5f,c.y-h*.5f,w,h);
    if(s->opening && !dc->reduce_motion) {
        // Ease the camera into the pause without moving collisions or the wave clock.
        float coast=1-expf(-s->opening/15.f);
        map=local(map,-s->velocity.x*.055f*coast,-s->velocity.y*.055f*coast,1);
        t+=.125f*coast;
    }
    floor_art(c,s->world,t,full,s->pos);
    float crowd=clampf((s->foes-65)/140.f,0,1);
    if (crowd>0) gfx_box(g,c.x-w/2,c.y-h/2,w,h,0,col_a(DARK,.36f*crowd),CLEAR,0,0);
    if (!small && !dc->covered && ((s->gates && s->gates<SV_SEARCH) || (s->outcome>0 && s->ending<SV_SEARCH))) {
        gfx_clip(g,0,0,0,0);
        return;
    }
    for (int i=0;i<s->shots;i++) if (s->shot[i].kind==SV_ZONE)
        shot(at(map,s->shot[i].pos),s->shot+i,t,calm,s->world);
    if (s->window && !small) for (int i=0;i<2;i++) {
        Canvas p=at(map,s->pad[i]);
        Col tint=i?GOLD:MINT;
        form(p,SH_CIRCLE,0,0,90,0,col_a(tint,.11f),tint,2,3);
        ring(p,81,1.5f,col_a(tint,.6f),1,-1);
        for (int j=0;j<12;j++) {
            float a=TAU*(j/12.f-.25f);
            form(p,SH_GEM,90*cosf(a),90*sinf(a),5,a,
                 s->charge[i]>j*10?tint:DARK,tint,1,0);
        }
        if (!s->charge[i]) icon(p,i?SV_MUG:SV_REGEN,tint);
        panel(p,-105,-128,210,32,10,col_a(DARK,.95f),tint,1,0);
        text(p,0,-123,18,i?boon_name[s->world]:"Heal 18 HP",tint);
        bar(p,-60,58,120,7,s->charge[i]/(float)SV_HZ,tint);
    }
    if (s->silk) {
        Canvas a=at(map,s->trail);
        for (int i=-3;i<=3;i++) {
            float x=s->board.y*3*i, y=-s->board.x*3*i;
            line(a,x,y,x+s->board.x*SV_DASH_RANGE,y+s->board.y*SV_DASH_RANGE,1.7f,col_a(spectrum(i+3),.7f));
        }
    }
    for (int i=0;i<s->drops;i++) {
        const SvDrop *d=s->drop+i;
        Canvas p=at(map,d->pos);
        if (fabsf(p.x-c.x)>w*.5f+44*k || fabsf(p.y-c.y)>h*.5f+44*k) continue;
        if (d->value<0) icon(p,SV_MALLOW,PINK);
        else {
            float size=d->value>1?10:6.8f;
            Col gem=d->value>1?col_hex(0x40fff0):col_hex(0x27efaf);
            form(p,SH_DIAMOND,0,0,size+2,0,DARK,CLEAR,0,0);
            form(p,SH_DIAMOND,0,0,size,0,gem,ICE,1.05f,1.5f);
            if (d->pulled && !calm) {
                SvPoint v=sv_mul(sv_unit(sv_sub(d->pos,s->pos)),24);
                line(p,0,0,v.x,v.y,1.4f,col_a(gem,.52f));
            }
        }
    }
    for(int i=0;i<s->supplies;i++) if(s->supply[i].prop)
        prop(at(map,s->supply[i].pos),s->world);
    if (s->decoy) duck(at(map,s->duck));
    // Keep chargers, armored units and guardians above the shoal. Skip offscreen detail.
    for (int pass=0;pass<3;pass++) for(int i=0;i<s->foes;i++) {
        const SvFoe *f=s->foe+i;
        int layer=f->kind==SV_BOSS?2:f->kind==SV_MITE?0:1;
        if (pass!=layer) continue;
        Canvas at_foe=at(map,f->pos);
        float extent=f->radius*2.7f*k;
        if (fabsf(at_foe.x-c.x)>w*.5f+extent || fabsf(at_foe.y-c.y)>h*.5f+extent) continue;
        enemy(at_foe,f,s->world,s,dc->reduce_motion?0:1);
    }
    for(int i=0;i<s->shots;i++) if(s->shot[i].kind!=SV_ZONE && s->shot[i].kind!=SV_HOSTILE)
        shot(at(map,s->shot[i].pos),s->shot+i,t,calm,s->world);
    for(int i=0;i<s->flashes;i++) flash(at(map,s->flash[i].a),s->flash+i,s->world,calm,full);
    if (s->head==SV_PRISM) for (int j=1;j<=(s->rank[SV_HEAD]>=3?3:2);j++) {
        Canvas e=at(map,s->path[(s->clock+SV_MEMORY-j*42)%SV_MEMORY]);
        Col color=col_hex(j%2?0x23eaff:0xff36c8);
        form(e,SH_CIRCLE,0,-10,16,0,col_a(color,.24f),col_a(color,.62f),2,0);
        for(int i=-1;i<=1;i+=2) line(e,5*i,-14,5*i,-8,2,color);
    }
    for(int i=0;i<s->foes;i++) {
        SvFoe *f=s->foe+i;
        Canvas p=at(map,f->pos);
        if (f->action && (f->kind==SV_MINI || f->kind==SV_ORBIT)) {
            int spread=f->kind==SV_MINI?2:0;
            for (int j=-spread;j<=spread;j++) {
                float a=atan2f(f->aim.y,f->aim.x)+j*.46f;
                float start=f->radius+8, end=start+64-f->action*.7f;
                line(p,start*cosf(a),start*sinf(a),end*cosf(a),end*sinf(a),2.7f,danger(s->world));
                form(p,SH_CIRCLE,end*cosf(a),end*sinf(a),4,0,danger(s->world),ICE,1,1);
            }
        }
        if (f->action>74) warning(p,f->aim,358,(146-f->action)/72.f,danger(s->world));
        if (f->kind==SV_BOSS && s->slamming && s->next_fan<=SV_WINDUP) {
            Canvas target=at(map,s->slam);
            Col edge=danger(s->world);
            float ready=1-s->next_fan/(float)SV_WINDUP;
            form(target,SH_CIRCLE,0,0,SV_SLAM_RADIUS,0,col_a(edge,.08f),DARK,8,0);
            if (ready>0) form(target,SH_CIRCLE,0,0,SV_SLAM_RADIUS*ready,0,
                              col_a(edge,.34f),col_a(ICE,.74f),2,0);
            ring(target,SV_SLAM_RADIUS,4,edge,2,-1);
            for (int j=0;j<16;j++) {
                float a=TAU*j/16, x=cosf(a), y=sinf(a);
                float len=calm?17:10+ready*29;
                line(target,146*x,146*y,(146-len)*x,(146-len)*y,3,j<16*ready?ICE:edge);
            }
            panel(target,-76,-119,152,33,8,DARK,edge,1,0);
            text(target,0,-114,19,"SLAM",edge);
            bar(target,-60,-91,120,4,ready,edge);
        } else if (f->kind==SV_BOSS && s->next_fan<=84) {
            float ready=1-s->next_fan/84.f;
            ring(p,234-30*ready,3,danger(s->world),3,-1);
            for (int j=0;j<12;j++) {
                float a=TAU*j/12;
                line(p,196*cosf(a),196*sinf(a),231*cosf(a+.08f),231*sinf(a+.08f),3,danger(s->world));
            }
        }
    }
    // Keep the most recent hit when several labels would cover one another.
    enum { MAX_LABELS=10 };
    SvPoint labels[MAX_LABELS];
    int shown=0;
    if (!small && dc->numbers) for (int i=0;i<SV_NUMBERS && shown<MAX_LABELS;i++) {
        const SvNumber *n=&s->number[(s->next_number+SV_NUMBERS-1-i)%SV_NUMBERS];
        int age=s->clock-n->age;
        if (!n->serial || age>=62) continue;
        Canvas p=at(map,n->pos);
        float y=-24-(calm?0:age*.65f), alpha=clampf((62-age)/18.f,0,1);
        SvPoint anchor={n->pos.x,n->pos.y+y};
        SvPoint offset=sv_sub(anchor,s->pos);
        if (fabsf(offset.x)>w/(2*k) || fabsf(offset.y)>h/(2*k)) continue;
        float visibility=smooth01((sqrtf(sv_sq(offset))-84)/96);
        if (visibility<.18f) continue;
        alpha*=visibility;
        float size=13+6*visibility;
        bool crowded=false;
        for (int j=0;j<shown;j++) if (fabsf(labels[j].x-anchor.x)<34 && fabsf(labels[j].y-anchor.y)<23) {
            crowded=true;
            break;
        }
        if (crowded) continue;
        labels[shown++]=anchor;
        char digits[16];
        snprintf(digits,sizeof digits,"%.0f",fmaxf(1,n->total));
        text(p,1,y+2,size,digits,col_a(DARK,alpha));
        text(p,0,y,size,digits,col_a(n->total>=30?GOLD:ICE,alpha));
    }
    if (s->freeze) gfx_box(g,c.x-w/2,c.y-h/2,w,h,0,col(0,.54f,1,.13f),CLEAR,0,0);
    for(int i=0;i<s->supplies;i++) {
        const SvSupply *a=s->supply+i;
        if(a->prop) continue;
        Canvas tile=at(map,a->pos);
        float lift=calm?0:3*sinf(a->age*.06f);
        lens(tile,0,20,28,7,0,col(0,0,0,.8f));
        tile=local(tile,0,lift,1);
        panel(tile,-24,-24,48,48,8,DARK,GOLD,3,4);
        supply_icon(tile,a->type);
    }
    if (s->treasure) {
        Canvas box=at(map,s->chest);
        glow(box,0,0,62,col_a(GOLD,.44f));
        for(int id=0;id<SV_FUSIONS;id++) if(sv_ready(s,id)) {
            const SvRecipe *recipe=sv_recipes+id;
            for(int j=-1;j<=1;j+=2) {
                float q=calm?1:.7f+.3f*sinf(4*t+j);
                Col ink=kit_color(s,j<0?recipe->first:recipe->second);
                glow(box,j*34,-10,42,col_a(ink,q));
                form(box,SH_DIAMOND,j*43,-18,9*q,0,ICE,ink,2,4);
            }
            break;
        }
        road_case(local(box,0,calm?0:3*sinf(t*4),1.1f),s->world,0,GOLD);
        text(box,0,-56,17,"STASH",GOLD);
    }
    float run=clampf(sqrtf(sv_sq(s->velocity))/245,0,1);
    float jump=s->hop && !calm ? 18*sinf(s->hop*TAU/(2*SV_DASH)) : 0;
    float hurt=s->safe?0:clampf((s->immune-50)/48.f,0,1);
    float cheer=s->reaction?(s->select==s->favorite?.6f:1)*sinf(TAU*s->reaction/160):0;
    SvPose pose={s->clock/120.f,s->step,run,s->face.x,s->face.y,calm?0:s->cast/24.f,
                 hurt,s->outcome<0?smooth01(s->ending/60.f):0,
                 s->outcome>0?1:cheer,calm};
    if (s->safe) {
        // Full outline for every protected tick. Only dashing leaves actor copies.
        if (!calm && !small) for (int j=3;j>=1;j--) {
            int lag=j*9, elapsed=SV_SAFE-s->safe+1;
            if (elapsed<=lag || elapsed>SV_DASH+lag) continue;
            Canvas past=at(map,s->path[(s->clock+SV_MEMORY-1-lag)%SV_MEMORY]);
            pose.silhouette=(.60f-.13f*j)*fminf(1,s->safe/12.f);
            pose.step=s->step-lag*.12f;
            sv_actor(g,past.x,past.y-k*jump,k*23,pose);
        }
        pose.silhouette=1;
        pose.step=s->step;
        Canvas shell=local(c,0,-jump+3,small?1.25f:1);
        stroke(shell,shape_at(shell,SH_HEX,0,0,65,56,0,col_a(DARK,.52f)),DARK,10,0);
        stroke(shell,shape_at(shell,SH_HEX,0,0,65,56,0,CLEAR),col_hex(0x23eefa),7,4);
        stroke(shell,shape_at(shell,SH_HEX,0,0,65,56,0,CLEAR),ICE,3,1);
    }
    if (s->immune && !s->safe) ring(c,45,1.8f,col_a(ICE,.42f),1,-1);
    if (s->sitting && !s->outcome) pose.seated=true;
    sv_actor(g,c.x,c.y-k*jump,k*(small?30:23),pose);
    if (s->rank[SV_UMBRELLA] && !s->shield) icon(local(c,27,-31,.45f),SV_UMBRELLA,MINT);
    if (s->head==SV_CODE && s->letters) {
        char word[12]; snprintf(word,sizeof word,"%.*s_",s->letters,sv_words[s->word]);
        label(c,FONT_MONO_BOLD,16,word,0,-65,AL_CENTER,MINT,.04f);
    }
    if (s->head==SV_CATS) for(int j=0;j<s->chord;j++) line(c,32+j*4,9,32+j*4,6-j*3,1.3f,PINK);
    if(!small) bar(c,-28,49,56,5,s->hp/(float)s->maxhp,s->hp<30?PINK:MINT);
    for(int i=0;i<s->shots;i++) if (s->shot[i].kind==SV_HOSTILE)
        shot(at(map,s->shot[i].pos),s->shot+i,t,calm,s->world);
    gfx_clip(g,0,0,0,0);
}

static Col kit_color(const Survivors *s,int id) {
    if(id==SV_HEAD) return sv_light(s->head);
    if(id==SV_SACK) return GOLD;
    if(id==SV_PENCIL) return col_hex(0xff9471);
    if(id==SV_PLANE_CARD) return col_hex(0x68caff);
    if(id==SV_LADDER_CARD) return col_hex(0xb19cff);
    return MINT;
}

static void upgrades(Canvas c,Canvas bottom,const Survivors *s,bool reduced,float time) {
    float h=200+108*s->choices, top=-h*.5f;
    char buf[100];
    bool lucky=s->choices==4;
    Col edge=lucky?GOLD:col_hex(worlds[s->world].color);
    panel(c,-421,top,842,h,32,col_a(col_hex(0x0a1020),.95f),edge,2.2f,6);
    panel(c,-404,top+15,808,h-30,22,CLEAR,col_a(edge,.25f),1,0);
    snprintf(buf,sizeof buf,"LEVEL  %02d    /    %s",s->level,lucky?"LUCKY DRAW":"UPGRADE");
    text(c,0,top+27,15,buf,edge);
    label(c,FONT_DISPLAY,36,"Pick one",0,top+49,AL_CENTER,ICE,.025f);
    sv_face(c.g,c.x-341*c.k,c.y+(top+64)*c.k,21*c.k,
            (SvPose){.time=reduced?0:s->clock/120.f,.dx=1,.dy=.4f+.15f*s->favorite,.calm=true});
    for (int i=0;i<s->choices;i++) {
        int id=s->offer[i], rank=s->rank[id]+1;
        const SvCard *card=sv_cards+id;
        bool weapon=sv_weapon(id), on=s->select==i, souvenir=id>=SV_SOUL;
        Col color=souvenir?GOLD:weapon?col_hex(0x78e8ff):col_hex(0xc3a7ff);
        float y=top+111+108*i;
        bool ready;
        int partner=sv_match(s,id,&ready);
        Col fill=on?col_mix(col_hex(0x101a32),color,.16f):col_hex(0x141d32);
        Col stroke=on?ICE:col_a(color,.36f);
        float phase=reduced?.5f:.5f-.5f*cosf(time*2.3f);
        Col tint=partner>=0?kit_color(s,partner):CLEAR;
        if(partner>=0) {
            fill=col_mix(fill,tint,.09f+.055f*phase);
            if(!on) stroke=col_a(tint,(ready?.68f:.36f)+phase*.18f);
        }
        panel(c,-380,y,760,96,14,fill,stroke,on?2.4f:ready?2:1.3f,on?3:0);
        if(partner>=0) {
            float x=-288+576*phase;
            line(c,x-68,y+1,x+68,y+1,ready?2.1f:1.35f,col_a(tint,.68f));
            for(int j=-1;j<=1;j+=2) ring(local(c,175+6*j,y+28-3*j,1),7,2,tint,1,-1);
            int slot=s->tether_rank?1:0;
            for(int j=1;j<partner;j++) if(s->rank[j]) slot++;
            Canvas mate=local(bottom,partner?737-slot*36:-728,18,1);
            glow(mate,0,0,36,col_a(tint,.29f+.44f*phase));
            ring(mate,16,1.8f,col_a(tint,.55f+.4f*phase),2,-1);
            icon(local(mate,0,0,.62f),partner,tint);
        }
        if(on) form(c,SH_KITE,-396,y+48,10,0,ICE,CLEAR,0,0);
        Canvas glyph=local(c,-319,y+48,1);
        if(weapon) form(glyph,SH_HEX,0,0,36,0,DARK,color,2,2);
        else panel(glyph,-32,-32,64,64,10,DARK,color,2,2);
        if(souvenir) {
            form(glyph,SH_GEM,0,0,21,.2f,col_hex(worlds[s->world].color),GOLD,2,2);
        } else icon(glyph,id,color);
        const char *name=id==SV_HEAD?sv_moves[s->head]:card->title;
        const char *effect=id==SV_HEAD?sv_effect(s->head,rank):card->effect;
        if(id==SV_HEAD && (s->fused&(1<<s->head))) {
            name=sv_recipes[s->head].name;
            effect=sv_recipes[s->head].line;
        }
        const char *pair=sv_pair(s,id);
        if (pair) { color=GOLD; effect=pair; }
        label(c,FONT_UI_BOLD,23,name,-260,y+16,AL_LEFT,ICE,0);
        label(c,FONT_UI,18,effect,-260,y+51,AL_LEFT,col_hex(0xd0ddee),0);
        label(c,FONT_UI_BOLD,14,pair?"PAIR BONUS":souvenir?"SOUVENIR":weapon?"WEAPON":"ITEM",345,y+20,AL_RIGHT,color,.13f);
        if (rank==1) snprintf(buf,sizeof buf,"NEW");
        else snprintf(buf,sizeof buf,"Rank %d → %d",rank-1,rank);
        label(c,FONT_UI_BOLD,17,buf,345,y+50,AL_RIGHT,ICE,.02f);
    }
    text(c,0,top+h-57,16,"↑  ↓   Choose           Space  /  South   Take",MUTED);
}

static void hud(void *state,Gfx *g,Rect r,const DrawCtx *dc) {
    Survivors *s=state;
    float u=dc->u;
    Canvas c={g,r.x+r.w*.5f,r.y+r.h*.5f,u};
    if(s->opening && !dc->covered) { treasure_panel(c,s,dc->reduce_motion,dc->detail>.75f); return; }
    Canvas top={g,c.x,r.y-90*u,u};
    Col accent=col_hex(worlds[s->world].color);
    char buf[160];
    panel(top,-770,0,1540,79,19,col_a(DARK,.94f),col_a(accent,.4f),1.3f,0);
    snprintf(buf,sizeof buf,"DECK   %d / 8     ·     WAVE   %d",s->stage+1,s->wave);
    label(top,FONT_UI_BOLD,14,buf,-741,10,AL_LEFT,accent,.09f);
    label(top,FONT_DISPLAY,30,worlds[s->world].name,-741,30,AL_LEFT,ICE,.025f);
    int remain=s->gates || s->outcome>0?0:(SV_DURATION-s->clock%SV_DURATION+119)/120;
    snprintf(buf,sizeof buf,"%02d:%02d",remain/60,remain%60);
    label(top,FONT_MONO_BOLD,38,buf,0,3,AL_CENTER,remain<=5?GOLD:ICE,0);
    for(int j=0;j<SV_HEADS;j++) {
        float x=-116+29*j;
        Col color=col_hex(worlds[s->route[j]].color);
        panel(top,x,59,24,7,2,j<=s->stage?color:col_hex(0x333e59),j==s->stage?ICE:CLEAR,j==s->stage?1.3f:0,0);
    }
    snprintf(buf,sizeof buf,"HP   %d / %d",s->hp,s->maxhp);
    label(top,FONT_UI_BOLD,15,buf,-454,11,AL_LEFT,ICE,.02f);
    bar(top,-454,37,250,10,s->hp/(float)s->maxhp,s->hp<30?PINK:MINT);
    bar(top,-454,55,250,5,1-s->cooldown/(float)sv_cooldown(s),GOLD);
    label(top,FONT_UI_BOLD,13,s->cooldown?"DASH":"DASH READY",-204,12,AL_RIGHT,GOLD,.04f);
    snprintf(buf,sizeof buf,"LEVEL   %02d",s->level);
    label(top,FONT_UI_BOLD,15,buf,204,12,AL_LEFT,ICE,.08f);
    snprintf(buf,sizeof buf,"%d / %d",s->xp,sv_need(s));
    label(top,FONT_MONO,14,buf,454,12,AL_RIGHT,MUTED,0);
    bar(top,204,40,250,12,s->xp/(float)sv_need(s),accent);
    label(top,FONT_UI_BOLD,14,"SCORE",740,10,AL_RIGHT,accent,.14f);
    snprintf(buf,sizeof buf,"%07d",s->score);
    label(top,FONT_MONO_BOLD,29,buf,740,29,AL_RIGHT,ICE,0);
    Canvas bottom={g,c.x,r.y+r.h+5*u,u};
    snprintf(buf,sizeof buf,"%s   ·   Rank %d",(s->fused&(1<<s->head))?sv_recipes[s->head].name:sv_moves[s->head],s->rank[SV_HEAD]);
    sv_face(g,bottom.x-728*u,bottom.y+17*u,10*u,(SvPose){.dx=.45f,.calm=true});
    label(bottom,FONT_UI_BOLD,16,buf,-692,7,AL_LEFT,sv_light(s->head),.03f);
    int partner=sv_partner(s->head);
    const char *active=s->rank[partner]?sv_pair(s,partner):
        s->rank[SV_SACK] && s->rank[SV_POLE]?"Pole + Sack  ·  Longer kicks":NULL;
    if (active) label(bottom,FONT_UI_BOLD,14,active,-397,8,AL_LEFT,GOLD,0);
    int slot=0;
    if(s->tether_rank) fusion_badge(local(bottom,737-slot++*36,18,.54f),SV_TETHER,true);
    for(int j=1;j<SV_CARDS;j++) if(s->rank[j]) {
        Canvas tile=local(bottom,737-slot++*36,18,.59f);
        if(j>=SV_SOUL) form(tile,SH_GEM,0,0,16,.2f,col_hex(worlds[j-SV_SOUL].color),GOLD,2,0);
        else icon(tile,j,sv_weapon(j)?kit_color(s,j):col_hex(0xc3a7ff));
    }
    if (dc->covered) return;

    if (!s->picking && (s->notice || s->rush || s->freeze)) {
        SvPower type=s->notice?s->last_power:s->freeze?SV_FREEZE:SV_RUSH;
        int left=type==SV_RUSH?s->rush:type==SV_FREEZE?s->freeze:0;
        if (left) snprintf(buf,sizeof buf,"%s   %ds",power_name[type],(left+119)/120);
        else snprintf(buf,sizeof buf,"%s",power_name[type]);
        panel(c,-735,-346,242,48,8,DARK,GOLD,2,0);
        supply_icon(local(c,-707,-322,.88f),type);
        label(c,FONT_UI_BOLD,17,buf,-678,-333,AL_LEFT,ICE,0);
    }
    if ((s->gates && s->gates<SV_SEARCH) || (s->outcome>0 && s->ending<SV_SEARCH)) {
        search(c,s,dc->reduce_motion);
        return;
    }
    if (!s->picking && s->clock<3*SV_HZ) {
        panel(c,-180,-298,360,70,18,col_a(DARK,.92f),accent,2,0);
        label(c,FONT_DISPLAY,33,"Find Bruddy.",0,-284,AL_CENTER,ICE,.02f);
    }
    if (!s->picking && (s->window || s->reward || s->boon)) {
        if (s->window) snprintf(buf,sizeof buf,"Stay in one circle for 1s    ·    %ds left",(s->window+119)/120);
        else if (s->boon) snprintf(buf,sizeof buf,"%s    ·    %ds",boon_name[s->world],(s->boon+119)/120);
        else snprintf(buf,sizeof buf,"Health restored    ·    +250 points");
        panel(c,-206,-363,412,37,12,col_a(DARK,.92f),GOLD,1,0);
        text(c,0,-356,18,buf,ICE);
    }
    int boss=sv_boss(s);
    int local_tick=s->clock%SV_DURATION;
    if (!s->picking && !s->gates && local_tick>=81*SV_HZ && local_tick<83*SV_HZ) {
        Col alert=danger(s->world);
        panel(c,-292,-273,584,88,18,col_a(DARK,.96f),alert,2,3);
        text(c,0,-264,15,"GUARDIAN   /   FINAL WAVE",alert);
        label(c,FONT_DISPLAY,32,guardians[s->world],0,-239,AL_CENTER,ICE,.04f);
    }
    if (boss>=0) {
        const SvFoe *f=s->foe+boss;
        panel(c,-200,-366,400,50,12,col_a(DARK,.91f),danger(s->world),1,0);
        text(c,0,-361,16,guardians[s->world],ICE);
        bar(c,-174,-335,348,7,f->hp/f->maxhp,danger(s->world));
    } else if (!s->picking && s->clock<6*SV_HZ) {
        panel(c,-342,261,684,78,14,col_a(DARK,.91f),col_a(accent,.48f),1.5f,0);
        text(c,0,273,18,"Move to dodge   ·   Space / South to dash   ·   Collect gems",ICE);
        text(c,0,304,16,use[s->head],accent);
    }
    if (s->gates) {
        int n=s->stage+2<SV_HEADS?2:1;
        snprintf(buf,sizeof buf,"%s cleared   ·   +%d points",worlds[s->world].name,750+50*s->stage);
        text(c,0,-259,20,buf,MINT);
        label(c,FONT_DISPLAY,36,n==2?"Choose the next Deck":"One Deck left",0,-222,AL_CENTER,ICE,.01f);
        for (int i=0;i<n;i++) {
            SvHead dest=s->route[s->stage+1+i];
            bool selected=i==s->gate_choice;
            Canvas gate=local(c,n==1?220:i?245:-245,0,1);
            Col edge=col_hex(worlds[dest].color);
            panel(gate,-140,-145,280,290,29,col_hex(worlds[dest].bg),selected?edge:col_a(edge,.52f),
                  selected?3:1,selected?8:0);
            ring(gate,90,1.8f,col_a(edge,.3f),1,-1);
            SvFoe sample={.kind=SV_BOSS,.radius=45,.serial=1};
            enemy(local(gate,0,-14,1),&sample,dest,NULL,0);
            text(gate,0,111,16,boon_name[dest],GOLD);
            label(gate,FONT_DISPLAY,28,worlds[dest].name,0,73,AL_CENTER,selected?ICE:MUTED,.02f);
            if (selected) form(gate,SH_KITE,0,169,13,-TAU/4,ICE,edge,2,3);
        }
        label(c,FONT_UI_BOLD,23,clue[s->stage],0,286,AL_CENTER,ICE,0);
        text(c,0,229,18,n==2?"←   →    Choose a Deck       Space / South   Enter":"Space / South   Enter",ICE);
    }
    if (s->transition) {
        panel(c,-283,-196,566,104,22,col_a(DARK,.94f),accent,2,1);
        snprintf(buf,sizeof buf,"DECK  %d  CLEAR",s->stage);
        text(c,0,-181,16,buf,MINT);
        label(c,FONT_DISPLAY,34,worlds[s->world].name,0,-157,AL_CENTER,ICE,.03f);
    }
    if (s->picking) {
        Canvas screen={g,gfx_w(g)*.5f,gfx_h(g)*.5f,u};
        rain(screen,s,dc->reduce_motion?0:(float)dc->t,dc->detail>.75f);
        upgrades(screen,bottom,s,dc->reduce_motion,(float)dc->t);
    }
}

static void *create(uint64_t seed,int mode) {
    Survivors *s=calloc(1,sizeof *s);
    sv_init(s,seed,survivors_head());
    return s;
}
static void tick(void *p,const Input *in,Events *q) { sv_tick(p,in,q); }
static void pilot(void *p,Input *in) { sv_pilot(p,in); }
static int score(void *p) { return ((Survivors *)p)->score; }
static int level(void *p) { return ((Survivors *)p)->stage+1; }
static bool over(void *p) {
    Survivors *s=p;
    return s->outcome && s->ending>=(s->outcome==1?235:98);
}
static const char *result(void *p) { return ((Survivors *)p)->outcome==1?"All eight!":"Wiped out."; }
static bool picking(void *p) { Survivors *s=p; return s->picking || s->gates || s->opening; }
const GameDef GAME_SURVIVORS={
    .id="survivors", .title="Bruddy Survivors", .genre="Survival roguelike",
    .blurb="Eight Decks. Zero Bruddies.",
    .over="Wiped out.", .nmodes=1, .modes={"Circuit"},
    .how={"Move with arrows, WASD or left stick. Your head fires on its own.",
          "Space / South   Dash through danger. Sit in a clear spot to heal.",
          "Collect gems, choose with ↑ ↓ and take with Space / South.",
          "Last 1m 45s on each Deck. Guardians give bonus points."},
    .create=create,.destroy=free,.tick=tick,.autopilot=pilot,.draw=draw,.hud=hud,
    .score=score,.level=level,.over_now=over,.paused_by_game=picking,.over_text=result
};
// Welcome's guide is a ring and two LED dashes. Keep this separate from
// Little Bro's costume rig. Dimensions follow welcome/ui/components/LilBro.qml.
static void guide(Canvas p,float t,float lean,bool calm) {
    const float size=228;
    float radius=.4f*size;
    float blink=calm?1:1-.88f*clampf(1-fabsf(fmodf(t+1.4f,4.2f)-2.1f)/.09f,0,1);
    Col accent=col_hex(0x38d9de);
    glow(p,0,0,181,col_a(accent,.27f));
    form(p,SH_CIRCLE,0,0,radius,0,col_a(col_hex(0x0b0d12),.97f),CLEAR,0,0);
    static const int stop[]={0,1,2,3,4,6,0};
    for(int i=0;i<144;i++) {
        int k=i/24;
        float a=TAU*(i/144.f-.25f+(calm?0:t/9));
        float b=a+TAU/144;
        Col color=col_mix(spectrum(stop[k]),spectrum(stop[k+1]),(i%24)/24.f);
        line(p,radius*cosf(a),radius*sinf(a),radius*cosf(b),radius*sinf(b),.055f*size,color);
    }
    for(int j=-1;j<=1;j+=2) {
        float x=size*(j*.13f+lean*.08f), y=-size*.02f;
        float r=size*.06f, half=size*.10f*blink;
        glow(p,x,y,46,col_a(accent,.52f));
        if (half<r) lens(p,x,y,r,half,0,ICE);
        else line(p,x,y-half+r,x,y+half-r,r,col_hex(0xffffff));
    }
}

static void room(Canvas c) {
    Col wall=col_hex(0x794337), wood=col_hex(0x512c2a), teak=col_hex(0xa86040);
    Col honey=col_hex(0xffb264), cream=col_hex(0xffe2a9), ink=col_hex(0x221828);
    panel(c,-800,-450,1600,900,0,wall,CLEAR,0,0);
    for(int i=-12;i<=12;i++) line(c,i*70,-450,i*70,128,1.1f,col_a(wood,.32f));
    glow(c,208,-160,690,col_a(honey,.42f));
    panel(c,-800,113,1600,337,0,wood,CLEAR,0,0);
    line(c,-800,105,800,105,13,ink);
    line(c,-800,98,800,98,3,teak);
    for(int i=-12;i<13;i++) line(c,i*78,121,i*145,450,1.4f,col_a(ink,.7f));
    for(int j=0;j<5;j++) line(c,-800,139+j*j*20,800,139+j*j*20,1.5f,col_a(ink,.6f));
    // Front door, a starry landing, brass hardware and a small entry mat.
    panel(c,-637,-339,521,490,31,ink,teak,10,0);
    panel(c,-608,-315,467,456,23,col_hex(0x141934),wood,6,0);
    glow(c,-346,-140,262,col_a(col_hex(0x5e71cb),.32f));
    for(int i=0;i<30;i++)
        form(c,SH_DIAMOND,-590+(i*73)%430,-298+(i*53)%226,i%3?1:3,0,ICE,CLEAR,0,0);
    for(int i=0;i<12;i++) {
        int height=102+(i*67)%127;
        panel(c,-604+i*38,137-height,38,height,1,col_hex(0x0d1020),CLEAR,0,0);
        for(int j=0;j<4;j++) line(c,-595+i*38,153-height+11*j,-588+i*38,153-height+11*j,2,col_a(i%2?GOLD:MINT,.33f));
    }
    panel(c,-621,-315,104,470,9,wood,teak,4,0);
    for(int i=0;i<2;i++) panel(c,-607,-296+i*220,76,194,6,wall,teak,3,0);
    lens(c,-541,-62,13,16,0,honey);
    line(c,-622,147,-137,147,6,teak);
    lens(c,7,253,645,108,0,ink);
    lens(c,7,249,635,104,0,col_hex(0x803f48));
    lens(c,7,245,579,87,0,col_hex(0xd78957));
    lens(c,7,245,563,81,0,col_hex(0x542f41));
    for(int j=-5;j<=5;j++) form(c,SH_DIAMOND,j*78,260,14,0,col_a(honey,.53f),CLEAR,0,0);
    // The clock on the wall already says five.
    Canvas clock=local(c,55,-229,1);
    lens(clock,0,5,74,74,0,ink);
    form(clock,SH_CIRCLE,0,0,71,0,cream,wood,7,0);
    for(int i=0;i<12;i++) {
        SvPoint v=sv_axis(i*TAU/12);
        line(clock,50*v.x,50*v.y,56*v.x,56*v.y,2.3f,wood);
    }
    line(clock,0,0,0,-43,3.2f,ink);
    line(clock,0,0,17,29,4,ink);
    form(clock,SH_OVAL,0,0,5,0,teak,CLEAR,0,0);
    // Framed view of the same sunset, then a shelf of Deck spines and a reading lamp.
    panel(c,354,-337,304,188,7,col_hex(0x362848),wood,12,0);
    panel(c,370,-321,272,156,1,CLEAR,honey,2,0);
    for(int j=-5;j<=5;j++) {
        float half=sqrtf(1-j*j/33.f)*53;
        line(c,502-half,-249+j*9,502+half,-249+j*9,3.6f,col_mix(cream,PINK,.5f+j*.09f));
    }
    for(int i=0;i<8;i++) form(c,SH_TRI,395+i*32,-197,24+(i*7)%15,-TAU/4,col_hex(0x251f38),CLEAR,0,0);
    panel(c,400,19,354,170,11,wood,ink,7,0);
    for (int i=0;i<2;i++) panel(c,416,36+i*67,322,55,3,ink,CLEAR,0,0);
    for (int i=0;i<13;i++) {
        float h=34+i*5%20;
        panel(c,424+i*23,90-h,21,h,2,col_k(spectrum(i),.68f),CLEAR,0,0);
        line(c,428+i*23,82,440+i*23,82,1.6f,cream);
    }
    for(int j=0;j<3;j++) panel(c,584+j*9,141-j*14,130-j*12,12,2,j==1?teak:cream,CLEAR,0,0);
    panel(c,392,10,370,18,5,teak,ink,3,0);
    lens(c,624,4,48,8,0,ink);
    line(c,624,-65,624,0,5,honey);
    glow(c,624,-64,322,col_a(honey,.64f));
    for(int i=0;i<22;i++) line(c,585-i,-111+i*2.6f,663+i,-111+i*2.6f,3,col_mix(honey,cream,i/21.f));
    lens(c,624,-55,62,8,0,cream);
    ring(local(c,510,-10,1),12,6,cream,0,-1);
    panel(c,462,-32,46,41,8,cream,CLEAR,0,0);
    for(int j=0;j<3;j++) line(c,472+j*12,-44,475+j*12,-58,1.6f,col_a(cream,.45f));
    glow(c,263,100,311,col_a(honey,.24f));
}

static void homecoming(Canvas c,float t,bool calm) {
    float enter=calm?1:smooth01((t-5.55f)/1.21f);
    float hand=calm?(t>=12.1f):smooth01((t-11.59f)/.61f);
    float lift=calm?(t>=10.1f):smooth01((t-9.96f)/.53f);
    float stride=calm?0:enter*13.2f;
    Canvas p=local(c,-430+enter*129,68+enter*16,1);
    float size=77;
    SvPose weary={.time=calm?0:t,.dx=.88f,.dy=.82f-lift*1.24f,
        .step=stride,.speed=4*enter*(1-enter),.calm=calm,.fatigue=1-.21f*lift,.present=hand};
    sv_actor(p.g,p.x,p.y,p.k*size,weary);
    // Eight pieces went home with him. None of them is the guide.
    lens(p,-69,-51,10,10,0,col_hex(0x78e0d5));
    form(p,SH_GEM,-15,121,11,.31f,col_hex(0xa74029),GOLD,1,0);
    form(p,SH_DIAMOND,33,105,10,.45f,col_hex(0x69bffc),ICE,1,0);
    panel(p,-35,35,14,14,2,col_hex(0x00d653),DARK,2,0);
    line(p,7,66,31,77,4,PINK);
    for(int j=0;j<5;j++) lens(p,-49+8*cosf(j*TAU/5),79+8*sinf(j*TAU/5),7,4,j*TAU/5,PINK);
    panel(p,-46,129,23,15,1,ICE,DARK,1,0);
    panel(p,43,-54,15,14,0,PINK,CLEAR,0,0);
    panel(p,40,-57,15,14,0,MINT,CLEAR,0,0);
    if (hand>.06f) note(local(p,161,91-150*hand,hand*1.36f));
}

void sv_credits(Gfx *g,float t,bool calm) {
    float width=gfx_w(g),height=gfx_h(g);
    Canvas c={g,width/2,height/2,fminf(width/1600,height/900)};
    Col black=col_hex(0x000000),cream=col_hex(0xffe3b1);
    gfx_box(g,0,0,width,height,0,black,CLEAR,0,0);
    if(t<2.25f) {
        text(c,0,-144,19,"BrOS    /    ARCADE",MINT);
        label(c,FONT_DISPLAY,53,"Bruddy Survivors",0,-92,AL_CENTER,ICE,.03f);
        text(c,0,-3,23,"Starring Little Bro",MUTED);
        label(c,FONT_UI_BOLD,26,"Bruddy does not appear in this game.",0,102,AL_CENTER,cream,0);
        return;
    }
    if(t<3.64f || t>=14.48f) return;
    room(c);
    float lean=calm?(t>=6.83f?-1:1):1-2*smooth01((t-6.42f)/.46f);
    float bob=calm?0:5*sinf(t*2.3f);
    lens(c,218,212,113,15,0,col_hex(0x2b1a27));
    guide(local(c,218,46+bob,1),t,lean,calm);
    if(t>=5.55f) homecoming(c,t,calm);
    if(!calm && t<4.3f) panel(c,-800,-450,1600,900,0,col_a(black,1-smooth01((t-3.64f)/.66f)),CLEAR,0,0);
    const char *line_text=t>=4.06f && t<6.14f?"...and that's the house.":
        t>=6.94f && t<9.21f?"Oh. Hey. Heard you were looking for me.":
        t>=9.65f && t<10.67f?"I was here.":
        t>=12.62f?"Is it still five?":NULL;
    if (line_text) {
        panel(c,-447,295,894,106,18,col_a(DARK,.95f),col_a(cream,.54f),1.7f,0);
        text(c,0,308,15,"BRUDDY",cream);
        label(c,FONT_UI_BOLD,31,line_text,0,334,AL_CENTER,ICE,0);
    }
}
