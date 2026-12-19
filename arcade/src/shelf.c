// BrOS Arcade • cartridge shelf. SPDX-License-Identifier: MIT
#include "shelf.h"
#include <math.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

static const unsigned tints[] = {0x59e1ff,0xff728f,0x46ffbc,0xb493ff,0x89ccff,0xff5379,
                                 0x7bb7ff,0xff79bc,0xb5ff83,0x4ae4ef,0xffca65,0xa5ed68};
static int motif(const Cartridge *c) {
    const char *names[] = {"skyland","dustline","rogue","unbound","gaia","radical-red",
                           "kakuro","blind-jump","gematrix","waternet","morrow","emerald-legacy"};
    for(int i=0;i<(int)(sizeof names / sizeof *names);i++) if(!strcmp(names[i],c->id)) return i;
    return 2;
}
#define box(X,Y,W,H,F,E) gfx_box(g,(X)*u,(Y)*u,(W)*u,(H)*u,3*u,F,E,1*u,0)
#define line(X,Y,A,B,R,C) gfx_line(g,(X)*u,(Y)*u,(A)*u,(B)*u,(R)*u,C,2*u)
#define text(X,Y,S,T,C,F) gfx_text(g,F,(S)*u,T,(X)*u,(Y)*u,AL_LEFT,C,0)
static void art(Gfx *g,float u,float x,float y,int i) {
    Col c=col_hex(tints[i]), dark=col_hex(0x101526), clear={0}, white=col_hex(0xfff4cf);
    gfx_clip(g,x*u,y*u,440*u,137*u);
    gfx_glow(g,(x+230)*u,(y+100)*u,216*u,col_a(c,.48));
    for(int j=0;j<70;j++){
        float a=x+(j*193)%439,b=y+(j*j*7)%117;
        box(a,b,2,2,col_a(white,.55),clear);
    }
    for(int k=0;k<3;k++) for(int j=0;j<110;j++){
        float h=sin(j*.13+i+k)*18+cos(j*.38+k)*6+cos(j*.075+i)*8;
        box(x+j*4,y+85+17*k+h,5,100,col_mix(dark,c,.31-.13*k),clear);
    }
    if(i==10){
        // Two watchtowers above a stone bridge at sunrise.
        Shape sun=shape(SH_CIRCLE,(x+220)*u,(y+58)*u,39*u,39*u);
        sun.fill=col_hex(0xff955e); gfx_push(g,&sun);
        for(int j=0;j<4;j++) box(x+173,y+55+j*9,94,2+j,col_hex(0xaf5c48),clear);
        box(x+131,y+90,178,32,dark,c);
        for(int j=0;j<3;j++){
            float a=x+169+43*j;
            box(a,y+96,16,29,col_hex(0x332440),clear);
            box(a-4,y+102,24,23,col_hex(0x332440),clear);
        }
        for(int j=0;j<2;j++){
            float a=x+106+j*181;
            box(a,y+43,47,86,dark,c);
            for(int k=0;k<3;k++)box(a+k*18,y+33,11,14,dark,c);
            box(a+20,y+59,7,21,white,clear);
            line(a+24,y+32,a+24,y+9,1,white);
            box(a+24,y+10,24,9,col_hex(0xff5b78),clear);
        }
    } else if(i==11){
        // Leafy canopy and a little trail crossing the water.
        for(int j=0;j<5;j++){
            float a=x+118+j*50,b=y+23+12*(j%2);
            box(a-5,b+28,10,58,dark,c);
            for(int k=0;k<3;k++){
                Shape leaf=shape(SH_DIAMOND,a*u,(b+19*k)*u,(16+k*6)*u,22*u);
                leaf.fill=col_mix(dark,c,.8f-.19f*k);leaf.edge=c;leaf.ew=u;gfx_push(g,&leaf);
            }
        }
        for(int j=0;j<7;j++)box(x+151+j*9,y+91+j*7,130-j*10,4,j%2?white:col_hex(0x3acecb),clear);
    } else if(i==6){
        for(int j=0;j<15;j++){
            float a=x+140+33*(j%5), b=y+20+33*(j/5);
            box(a,b,30,30,j%4?dark:c,c);
            if(j%4)line(a+6,b+24,a+24,b+6,1,c);
        }
    } else if(i==7){
        for(int j=0;j<4;j++){
            float r=(52-j*12)*u;
            Shape ring=shape(SH_RING,(x+220)*u,(y+68)*u,r,r);
            ring.p1=r;ring.ew=2*u;ring.edge=c;ring.glow=3*u;gfx_push(g,&ring);
        }
        line(x+136,y+102,x+302,y+34,2,white);
    } else if(i==8){
        for(int j=0;j<12;j++){
            Shape gem=shape(SH_DIAMOND,(x+157+j%4*42)*u,(y+32+j/4*36)*u,16*u,15*u);
            gem.fill=j%3?c:white; gem.edge=c;gem.ew=u;gfx_push(g,&gem);
        }
    } else if(i==9){
        for(int j=0;j<4;j++){
            float a=x+140+40*j,b=y+(j%2?86:44);
            line(a,b,a+40,b,5,c);line(a+40,b,a+40,y+130-(b-y),5,c);
            box(a-6,b-6,12,12,white,clear);
        }
    } else if(i==2){
        for(int k=0;k<3;k++){
            Shape s=shape(SH_GEM,(x+220+(k-1)*51)*u,(y+72+(k!=1)*15)*u,(k==1?48:20)*u,48*u);
            s.fill=c;s.edge=white;s.ew=2*u;s.glow=9*u;gfx_push(g,&s);
        }
    } else if(i==1){
        Shape sun=shape(SH_CIRCLE,(x+220)*u,(y+60)*u,48*u,48*u);
        sun.fill=col_hex(0xffae70);gfx_push(g,&sun);
        for(int j=0;j<6;j++)box(x+164,y+58+j*8,112,2+j*.65,dark,clear);
        for(int j=-1;j<=1;j+=2){
            line(x+220+j*15,y+79,x+220+j*143,y+137,2,c);
            box(x+208+j*43,y+96,24,26,dark,c);
            box(x+212+j*38,y+91,16,7,white,clear);
        }
        box(x+184,y+77,72,28,dark,c);
        box(x+193,y+82,54,10,col_hex(0x954373),clear);
        box(x+166,y+96,108,17,dark,c);
        for(int j=-1;j<=1;j+=2){box(x+174+(j+1)*36,y+100,20,6,c,clear);}
    } else if(i==4){
        for(int j=0;j<7;j++)box(x+128+j*12,y+114-j*13,184-j*24,12,col_mix(dark,c,.12+j*.045),c);
        for(int j=0;j<7;j++)box(x+202+j*2,y+114-j*13,36-j*4,12,dark,clear);
        box(x+198,y+18,44,19,dark,c);
        box(x+192,y+14,56,6,white,clear);
    } else if(i==3){
        for(int j=-23;j<=23;j++){
            float a=x+218+j*4,b=y+15+abs(j)*4;
            box(a,b,5,128,col_mix(dark,c,j>0?.33:.75),clear);
            box(a,b,5,7+((j*j)%13),white,clear);
        }
        for(int j=-1;j<=1;j++){
            float a=x+206+j*33,b=y+39+abs(j)*20;
            box(a,b,28,95,dark,c);box(a+10,b+12,7,13,white,clear);
        }
    } else if(i==5){
        for(int j=0;j<10;j++){
            float a=x+175+j*5;
            box(a,y+20+j*5,47,6,c,clear);
            box(a,y+110-j*5,47,6,white,clear);
        }
    } else {
        for(int j=-2;j<=2;j++){
            float a=x+207+j*29,b=y+33+abs(j)*12;
            box(a,b,26,83-b+y,dark,c);box(a+9,b+9,7,10,white,clear);
        }
        for(int j=0;j<10;j++){box(x+139+j*7,y+81+j*4,162-j*14,5,col_mix(c,dark,j*.1),clear);}
        if(i==0){line(x+220,y+33,x+220,y+9,1,white);box(x+220,y+9,25,11,col_hex(0xff627b),clear);}
    }
    gfx_clip(g,0,0,0,0);
}
// The launcher glyph also marks an empty shelf.
void shelf_glyph(Gfx *g, float cx, float cy, float size) {
    const Palette *pal = gfx_palette(g);
    const float k = size / 512.f;
    Col shell = col_mix(pal->bg, pal->accent, .17f), ink = col_a(pal->bg, 1);
    Col edge = col_white_hot(pal->accent, .34f);
    gfx_box(g, cx-168*k, cy-132*k, 336*k, 308*k, 24*k, shell, edge, 10*k, 9*k);
    gfx_box(g, cx-195*k, cy-175*k, 390*k, 64*k, 16*k, ink, edge, 10*k, 8*k);
    gfx_box(g, cx-120*k, cy-68*k, 240*k, 152*k, 12*k, ink, pal->accent2, 6*k, 5*k);
    Shape mark = shape(SH_KITE, cx+5*k, cy+8*k, 56*k, 55*k);
    mark.type = SH_KITE + 16 * SF_CONIC;
    mark.fill = mark.edge = col(1,1,1,1);
    mark.ew = 5*k;
    mark.glow = 8*k;
    gfx_push(g, &mark);
    for (int i=0; i<7; i++) {
        Col c = pal_rainbow(pal, i/7.f);
        gfx_line(g, cx+(i-3)*35*k, cy+122*k, cx+(i-3)*35*k, cy+148*k, 9*k, c, 4*k);
    }
}

static int first(const Shelf *s){ return s->selected/6*6; }
int shelf_hit(const Shelf *s,float x,float y){
    if(s->stage)return -1;
    for(int i=0;i<s->count;i++){
        int n=i-first(s);
        if(n<0 || n>=6)continue;
        float dx=x-100-n%3*480,dy=y-209-n/3*337;
        if(dx>=0 && dx<=440 && dy>=0 && dy<=248)return i;
    }
    return -1;
}

void shelf_draw(Gfx *g,const Shelf *s,Post post){
    float u=fminf(gfx_w(g)/1600.f,gfx_h(g)/900.f);
    Col white=col_hex(0xf4f6ff),muted=col_hex(0xbac8e1),mint=col_hex(0x46ffbc),dark=col_hex(0x101526);
    bool focus=s->stage!=CART_BROWSE;
    const Cartridge *current=&s->items[s->selected];
    gfx_background(g,1,false);
    for(int j=0;j<140;j++)line(100+10*j,122,110+10*j,122,1,pal_rainbow(gfx_palette(g),j/140.f));
    for(int i=0;i<s->count;i++){
        bool hot=i==s->selected;
        int n=i-first(s);
        if(n<0 || n>=6 || (focus && !hot))continue;
        float x=focus?580:100+n%3*480,y=focus?183:209+n/3*337;
        int m=motif(&s->items[i]);
        Col c=col_hex(tints[m]);
        gfx_box(g,x*u,y*u,440*u,248*u,15*u,dark,col_a(c,hot?1:.48),hot?3*u:u,hot?12*u:0);
        art(g,u,x,y,m);
        line(x+10,y+137,x+430,y+137,1,col_a(c,.65));
    }
    if (!focus && !s->count) {
        gfx_glow(g,800*u,370*u,222*u,col_a(mint,.09f));
        shelf_glyph(g,800*u,370*u,225*u);
    }
    if(s->stage==CART_DOWNLOAD)for(int i=0;i<40;i++){
        Col c=i*100<40*s->percent?mint:col_hex(0x334456);
        box(401+20*i,630,16,12,c,c);
    }
    gfx_finish(g,&post);
    text(100,22,17,"BrOS   /   ARCADE",mint,FONT_MONO_BOLD);
    text(98,43,54,"Cartridges",white,FONT_DISPLAY);
    if(!focus){
        gfx_text(g,FONT_UI_BOLD,19*u,s->counted?"R   Find local games":"Looking for local games…",
                 1500*u,65*u,AL_RIGHT,muted,0);
        if(s->count){
            text(100,151,31,first(s)?"Local games":"Free games",white,FONT_DISPLAY);
            if(!first(s))text(345,159,19,s->summary,muted,FONT_UI);
        }
        if(s->count>6){
            char label[72];
            if(!first(s))snprintf(label,sizeof label,"%d local %s    PgDn →",s->count-6,s->count==7?"game":"games");
            else snprintf(label,sizeof label,"← PgUp    Free games");
            gfx_text(g,FONT_UI_BOLD,19*u,label,1500*u,157*u,AL_RIGHT,mint,0);
        }
        for(int i=0;i<s->count;i++){
            int n=i-first(s);
            if(n<0 || n>=6)continue;
            const Cartridge *l=&s->items[i];
            float x=100+n%3*480,y=209+n/3*337;
            float title_px=28*u;
            float title_w=gfx_text_w(g,FONT_DISPLAY,title_px,l->title,0);
            float space=(l->local?404:284)*u;
            if(title_w>space && space>0)title_px*=space/title_w;
            gfx_text(g,FONT_DISPLAY,title_px,l->title,(x+18)*u,(y+145)*u,AL_LEFT,white,0);
            text(x+18,y+209,18,l->line,muted,FONT_UI);
            char size[64];
            if(l->local)snprintf(size,sizeof size,"Ready here · %s",l->size);
            else {
                gfx_text(g,FONT_UI_BOLD,16*u,"From author",(x+421)*u,(y+153)*u,AL_RIGHT,muted,0);
                snprintf(size,sizeof size,"%s download",l->size);
            }
            float author_px=16*u;
            float author_w=gfx_text_w(g,FONT_UI_BOLD,author_px,l->author,0);
            float room=387*u-gfx_text_w(g,FONT_MONO,16*u,size,0);
            if(author_w>room && room>0)author_px*=room/author_w;
            gfx_text(g,FONT_UI_BOLD,author_px,l->author,(x+18)*u,(y+182)*u,AL_LEFT,col_hex(tints[motif(l)]),0);
            gfx_text(g,FONT_MONO,16*u,size,(x+421)*u,(y+182)*u,AL_RIGHT,l->local?mint:white,0);
        }
        const char *hint="Games appear automatically when Arcade finds them on your computer or you drop them here.";
        bool empty=s->count==0;
        if(!empty)hint=current->local?"Play offline or drop a file or folder here to find more games.":
                                       "Only the game you choose downloads. Already have it? Drop the file or folder here.";
        float y=empty?504:s->count-first(s)<=3?515:805;
        gfx_text(g,FONT_UI,(empty?24:19)*u,hint,(empty?800:100)*u,y*u,empty?AL_CENTER:AL_LEFT,muted,0);
    }else{
        char credit[140],title[210],status[240];
        snprintf(credit,sizeof credit,"%s   /   %s",current->author,current->version);
        float title_px=30*u, title_w=gfx_text_w(g,FONT_DISPLAY,title_px,current->title,0);
        if(title_w>404*u)title_px*=404*u/title_w;
        gfx_text(g,FONT_DISPLAY,title_px,current->title,598*u,331*u,AL_LEFT,white,0);
        float credit_px=19*u, credit_w=gfx_text_w(g,FONT_MONO,credit_px,credit,0);
        if(credit_w>404*u)credit_px*=404*u/credit_w;
        gfx_text(g,FONT_MONO,credit_px,credit,598*u,371*u,AL_LEFT,mint,0);
        if(s->count && !current->local){
            char source[80];
            snprintf(source,sizeof source,"From author · %s download",current->size);
            text(598,399,17,source,muted,FONT_UI_BOLD);
        }
        const char *help="Starts by itself when it’s ready.";
        if(s->stage==CART_WAIT){
            snprintf(title,sizeof title,"Looking for your copy of %s",s->need);
            help="Plug in a reader, or drop a file or folder here.";
            if(*s->found)snprintf(status,sizeof status,"Found %s. This game needs %s.",s->found,s->need);
            else snprintf(status,sizeof status,"Checking Downloads and connected drives");
        }else if(s->stage==CART_PREPARE){
            snprintf(title,sizeof title,"Opening %s",current->title);
            snprintf(status,sizeof status,"Checking local files");
        }else if(s->stage==CART_ERROR){
            snprintf(title,sizeof title,s->retry?"Couldn’t download %s":"Couldn’t open %s",
                     s->count?current->title:"Cartridges");
            help=s->error ? s->error : "Reopen Cartridges to try again.";
            *status=0;
        }else if(s->stage==CART_LAUNCH){
            snprintf(title,sizeof title,"Starting %s",current->title);
            help="";
            *status=0;
        }else{
            snprintf(title,sizeof title,"Downloading %s",current->title);
            snprintf(status,sizeof status,"%s",*s->progress?s->progress:"Connecting…");
        }
        float px=43*u;
        float w=gfx_text_w(g,FONT_DISPLAY,px,title,0);
        if(w>1400*u)px*=1400*u/w;
        gfx_text(g,FONT_DISPLAY,px,title,800*u,484*u,AL_CENTER,white,0);
        gfx_text(g,FONT_UI,23*u,help,800*u,556*u,AL_CENTER,muted,0);
        gfx_text(g,FONT_MONO,19*u,status,800*u,670*u,AL_CENTER,mint,0);
    }
    text(100,840,19,s->stage==CART_ERROR && s->retry?"Enter   Try again       /       Esc   Back":
         s->stage==CART_ERROR?"Esc   Back":focus?"Esc   Cancel":!s->count?"Esc   Back":
         current->local?"Enter   Play       /       Arrows   Browse       /       Esc   Back":
         "Enter   Download and play       /       Arrows   Browse       /       Esc   Back",mint,FONT_UI_BOLD);
    gfx_flush(g);
}
