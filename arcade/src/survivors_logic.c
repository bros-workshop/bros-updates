// Bruddy Survivors. SPDX-License-Identifier: MIT
#include "survivors_logic.h"
#include <string.h>

const char *const sv_ids[SV_HEADS] = {"ring","fire","fog","code","sun","cats","mullet","prism"};

#define HZ SV_HZ
#define TAU 6.2831853f
#define ZERO ((SvPoint){0,0})
#define TICK(v) do { if ((v)>0) (v)--; } while (0)

const char *const sv_moves[SV_HEADS] = {
    "Glass Ring", "Torch", "Dry Ice", "Backspace", "Sunset", "Sound Check", "On Hold", "Afterimage"
};
const char *const sv_words[] = {"NOPE","SHH","LATER","BYE"};

const SvCard sv_cards[SV_CARDS] = {
    {"Deck head","Faster casts and more damage.","",5},
    {"Tie Shoes","+12% walking speed.","He has no shoes.",3},
    {"Hacky Sack","Bounce a kick across seven targets.","Don't let it drop.",3},
    {"Umbrella","Block a shot every five seconds.","He packed it. Somehow.",1},
    {"Whittled Duck","Draw the crowd away for 4s.","Not a good duck.",2},
    {"Paper Plane","Pierce a line out and back.","Mostly goes left.",3},
    {"Long Ladder","Clear a wide path through the crowd.","Longer than it should be.",3},
    {"Good Grip","Dash sooner and shove clutter aside.","Muscle memory.",2},
    {"Marshmallow","Heal 20 and gain 10 max health.","Slightly on fire.",99},
    {"Second Wind","+35% pickup reach.","It's a draft, really.",4},
    {"Folding Chair","Sit to repel clutter and heal faster.","Best seat out here.",1},
    {"Tent Pole","Strike ahead and behind in a line.","It does this.",4},
    {"Pencil","Hit the strongest foe and splash nearby enemies.","Almost had it.",4},
    {"Camp Mug","All weapons fire 8% faster.","Still warm.",3},
    {"Trail Mix","Heal 1 HP every 3s per rank.","",3},
    {"Silk","Dashes leave a cutting ribbon for 2s.","",1},
    {"Warm Rock","Send out fire when you take a hit.","",1},
    {"Black Ice","Dashes leave a slowing ice trail.","",1},
    {"Undo","Survive a fatal hit once per Deck.","",1},
    {"Golden Hour","Fire faster in the final ten seconds.","",1},
    {"Cat's Paw","Bat away the biggest foe every 12s.","",1},
    {"Out of Office","Freeze a crowd for 2s every 20s.","",1},
    {"Carbon Copy","Every fifth cast repeats.","",1}
};
const char *sv_effect(SvHead head, int rank) {
    static const char *const special[SV_HEADS][2] = {
        {"Cast a second returning ring.", "Crossing rings spark on impact."},
        {"Leave a trail of burning coals.", "Stop to ignite your trail."},
        {"Frost bursts into four shards.", "Fog lures the crowd away."},
        {"Type two letters at once.", "Finish a word to erase a column."},
        {"Sunbeams come back.", "Slow everything below the horizon."},
        {"Double the center of each pulse.", "Every eighth beat hits all around."},
        {"Calls reach across the crowd.", "Dismiss clutter when calls end."},
        {"A third echo joins the line.", "Dashes pull echoes through the crowd."}
    };
    if (rank==3 || rank==5) return special[head][rank==5];
    static const char *const specialty[SV_HEADS]={
        "Sweep the crowd. Armor resists the ring.",
        "Burn through heavy armor with hot coals.",
        "Slow pursuers and shatter frozen groups.",
        "Finish a word to clear a packed crowd.",
        "Pierce both sides at long range.",
        "Push enemies back with a wide beat.",
        "Cover your back and freeze the crowd.",
        "Fire from past positions as you escape."
    };
    return specialty[head];
}

int sv_need(const Survivors *s) { return s->level==1 ? 9 : 10+s->level*10+s->level*s->level; }
int sv_cooldown(const Survivors *s) { return HZ*(5-s->rank[SV_GRIP])/2; }
int sv_wave(int clock) {
    int t=(clock%SV_DURATION)/HZ;
    return t<21 ? 1 : t<47 ? 2 : t<83 ? 3 : 4;
}
int sv_boss(const Survivors *s) {
    if (s->boss) for (int i=0;i<s->foes;i++) if (s->foe[i].kind==SV_BOSS) return i;
    return -1;
}

static float dot(SvPoint a, SvPoint b) { return a.x*b.x+a.y*b.y; }
static float distance2(SvPoint a, SvPoint b) { return sv_sq(sv_sub(a,b)); }
static SvPoint shift(SvPoint p, SvPoint dir, float dist) { return sv_add(p,sv_mul(dir,dist)); }
static SvPoint rotate(SvPoint p, float angle) {
    SvPoint r=sv_axis(angle);
    return (SvPoint){p.x*r.x-p.y*r.y,p.x*r.y+p.y*r.x};
}

static void flash(Survivors *s, SvFlashKind kind, SvPoint a, SvPoint b, float radius, int duration) {
    if (s->flashes < SV_FLASHES)
        s->flash[s->flashes++]=(SvFlash){a,b,kind,s->head,0,duration,radius};
}
static void cue(Survivors *s, Events *ev, int type) {
    bool strong=type==EV_LEVEL || type==EV_DIE || type==EV_POWER || type==EV_BUST;
    if (!strong && s->sound_wait) return;
    ev_push(ev,type,s->pos.x,s->pos.y,0);
    s->sound_wait=strong ? 48 : 16;
}

static void spawn(Survivors *s, SvKind kind, SvPoint pos) {
    if (s->foes>=SV_FOES) return;
    static const float health[]={10,24,34,14,480,22,16,185}, radius[]={16,13,31,17,150,21,18,46};
    float hp=health[kind];
    if (s->stage>1) hp *= 1+.155f*(s->stage-1);
    if (s->stage>=2 && kind==SV_TANK) hp*=1.55f;
    if (kind==SV_BOSS) hp*=1.2f+.17f*s->stage+(s->fused?.32f:0);
    s->foe[s->foes++]=(SvFoe){.pos=pos,.kind=kind,.hp=hp,.maxhp=hp,.radius=radius[kind],
                               .serial=++s->next_serial,.birth=18};
    s->foe[s->foes-1].brood=(s->next_serial/6)%3;
}

void sv_init(Survivors *s, uint64_t seed, SvHead head) {
    memset(s,0,sizeof *s);
    rng_seed(&s->spawn,seed);
    rng_seed(&s->draw,seed^0xd0ca);
    rng_seed(&s->loot,seed^0x51dc);
    rng_seed(&s->taste,seed^0x5a);
    rng_seed(&s->lucky,seed^0xac4);
    s->head=head;
    s->world=head;
    Rng order;
    rng_seed(&order,seed^0x8f01);
    for (int i=0;i<SV_HEADS;i++) s->route[i]=(head+i)%SV_HEADS;
    for (int i=SV_HEADS-1;i>1;i--) {
        int j=1+rng_int(&order,i);
        SvHead swap=s->route[i];
        s->route[i]=s->route[j];
        s->route[j]=swap;
    }
    s->rank[SV_HEAD]=s->level=s->wave=1;
    s->hp=s->maxhp=100;
    s->face=s->aim=(SvPoint){1,0};
    s->formation=rng_int(&s->spawn,3);
    s->chime=1;
    for (int j=0;j<7;j++) spawn(s,SV_MITE,sv_mul(sv_axis((j-3)*.33f),245+j*38));
}

bool sv_weapon(int card) {
    return card==SV_HEAD || card==SV_SACK || card==SV_PLANE_CARD || card==SV_LADDER_CARD ||
           card==SV_POLE || card==SV_PENCIL;
}

const SvRecipe sv_recipes[SV_FUSIONS]={
    {SV_HEAD,SV_POLE,"Turnstile","Spins twice. Throws rings at anyone cutting the line."},
    {SV_HEAD,SV_PENCIL,"Fireworks","Finds the biggest problem and goes off in it."},
    {SV_HEAD,SV_PLANE_CARD,"Cold Front","Two gliders cross. Everything under the trails freezes."},
    {SV_HEAD,SV_SACK,"Delete Key","Bounces between enemies, then erases the line it drew."},
    {SV_HEAD,SV_LADDER_CARD,"Solar Rails","Two beams, a ladder of light, and no safe rung."},
    {SV_HEAD,SV_SACK,"Bass Drop","A speaker that bounces. Every landing is the drop."},
    {SV_HEAD,SV_PENCIL,"Red Tape","Stamps the crowd, then ties everyone up in it."},
    {SV_HEAD,SV_PLANE_CARD,"Ghost Flight","Everywhere you just were launches a plane."},
    {SV_POLE,SV_SACK,"Tetherball","It's on a rope. They are not safe."}
};

int sv_partner(SvHead head) { return sv_recipes[head].second; }

bool sv_ready(const Survivors *s,int id) {
    const SvRecipe *r=&sv_recipes[id];
    return (id==(int)s->head || id==SV_TETHER) && !(s->fused&(1<<id)) &&
           s->rank[r->first]>=2 && s->rank[r->second]>=2;
}

// The same recipe drives the card tint, its partner in the kit, and the case.
int sv_match(const Survivors *s,int card,bool *ready) {
    int partner=-1;
    *ready=false;
    for(int i=0;i<SV_FUSIONS;i++) {
        if ((i!=(int)s->head && i!=SV_TETHER) || (s->fused&(1<<i))) continue;
        const SvRecipe *r=&sv_recipes[i];
        int other=card==r->first?r->second:card==r->second?r->first:-1;
        if(other<0 || !s->rank[other] || sv_ready(s,i)) continue;
        if (s->rank[other]>=2 && s->rank[card]==1) { *ready=true; return other; }
        if (!s->rank[card] || s->rank[card]==1) partner=other;
    }
    return partner;
}

static void fuse(Survivors *s,int id,Events *ev) {
    const SvRecipe *r=&sv_recipes[id];
    s->fused|=1<<id;
    s->reveal=id+1;
    s->options=0;
    s->opening=1;
    // The starting head still owns the face and route. Its cast is replaced.
    if (r->first==SV_HEAD) {
        s->return_ring=s->double_cast=s->reload=0;
        s->rank[SV_HEAD]=(int)fmaxf(s->rank[SV_HEAD],s->rank[r->second]);
    } else {
        s->tether_rank=(s->rank[r->first]+s->rank[r->second]+1)/2;
        s->rank[r->first]=0;
    }
    s->rank[r->second]=0;
    ev_push(ev,EV_STASH,0,0,24);
}

const char *sv_pair(const Survivors *s,int card) {
    static const char *const effect[]={
        "Ring + Pole  ·  Slow armored foes", "Torch + Pencil  ·  Ignite the impact",
        "Dry Ice + Plane  ·  Chill the flight path", "Backspace + Sack  ·  Mark each bounce",
        "Sunset + Ladder  ·  Reach farther", "Sound Check + Sack  ·  Two more bounces",
        "On Hold + Pencil  ·  Stun the target", "Afterimage + Plane  ·  Launch an echo"
    };
    if (!(s->fused&(1<<s->head)) && card==sv_partner(s->head)) return effect[s->head];
    if (!(s->fused&(1<<SV_TETHER)) && ((card==SV_POLE && s->rank[SV_SACK]) || (card==SV_SACK && s->rank[SV_POLE])))
        return "Pole + Sack  ·  Longer kicks";
    return NULL;
}
static void offer(Survivors *s, Events *ev) {
    s->xp-=sv_need(s);
    s->level++;
    int pool[SV_SOUL], n=0;
    for (int i=0; i<SV_SOUL; i++) {
        if (s->rank[i]>=sv_cards[i].cap) continue;
        if (i==SV_UMBRELLA && s->clock<12*HZ) continue;
        pool[n++]=i;
    }
    // Even a build that took every weapon rank can still raise Pencil's damage.
    int weapons=0;
    for (int i=0;i<n;i++) weapons+=sv_weapon(pool[i]);
    if (!weapons) pool[n++]=SV_PENCIL;
    // Reserve a weapon and an item before rolling the open slot.
    for (int i=0;i<3;i++) {
        int j=-1, count=0;
        for (int k=0;k<n;k++) {
            if (i<2 && sv_weapon(pool[k])!=(i==0)) continue;
            if (!rng_int(&s->draw,++count)) j=k;
        }
        if (j<0) { s->score+=500; return; }
        if (!i && pool[0]==SV_HEAD && rng_int(&s->draw,2)) j=0;
        s->offer[i]=pool[j];
        pool[j]=pool[--n];
    }
    s->choices=3;
    if (!s->rank[SV_SOUL+s->world] && (!rng_int(&s->lucky,7) || (!s->lucky_count && s->level>=9))) {
        s->offer[s->choices++]=SV_SOUL+s->world;
        s->lucky_count++;
    }
    s->select=0;
    s->favorite=(rng_int(&s->taste,s->choices)+s->head)%s->choices;
    s->nudge=0;
    s->picking=1;
    cue(s,ev,EV_LEVEL);
}

static void upgrade(Survivors *s,int card) {
    s->rank[card]++;
    if (card==SV_MALLOW) {
        s->maxhp+=10;
        s->hp=(int)fminf(s->maxhp,s->hp+20);
    }
    if (card==SV_GRIP && s->cooldown>sv_cooldown(s)) s->cooldown=sv_cooldown(s);
}

// Roll once on contact. A skip ends only the presentation, never the reward.
static void collect(Survivors *s,SvPower type,Events *ev);
static void open_chest(Survivors *s,Events *ev) {
    s->treasure=false;
    s->opening=1;
    s->prizes=0;
    s->options=s->option_sel=s->reveal=0;
    for(int id=0;id<SV_FUSIONS;id++) if(sv_ready(s,id)) s->option[s->options++]=id;
    if(s->options==1) fuse(s,s->option[0],ev);
    if(s->options || s->reveal) return;
    int roll=rng_int(&s->loot,20);
    int count=roll==0?3:roll<6?2:1;
    for(int n=0;n<count;n++) {
        int card=-1;
        // Prefer different items before repeating a rank on a small kit.
        for(int pass=0;pass<2 && card<0;pass++) {
            int eligible=0;
            for(int i=0;i<SV_SOUL;i++) {
                if(!s->rank[i] || s->rank[i]>=sv_cards[i].cap) continue;
                bool used=false;
                for(int j=0;j<n;j++) if(s->prize[j]==i) used=true;
                if(!pass && used) continue;
                if(!rng_int(&s->loot,++eligible)) card=i;
            }
        }
        s->prize[n]=card;
        if (card<0 && count>1) {
            static const SvPower extra[]={SV_FREEZE,SV_RUSH,SV_SEND};
            s->prize[n]=-2;
            s->prize_rank[n]=extra[n];
            collect(s,extra[n],ev);
        } else if (card<0) {
            // Base health is always owned, even with a fully capped kit.
            s->maxhp+=10;
            s->hp+=10;
            s->prize_rank[n]=s->maxhp;
        } else {
            upgrade(s,card);
            s->prize_rank[n]=s->rank[card];
        }
        s->prizes++;
    }
    ev_push(ev,EV_STASH,0,0,8*(count-1));
}

static void choose(Survivors *s, const Input *in, Events *ev) {
    if (s->picking<30) { s->picking++; return; }
    if (s->picking<180) s->picking++;
    TICK(s->nudge);
    int delta=in->pressed[ACT_RIGHT]+in->pressed[ACT_DOWN]-in->pressed[ACT_LEFT]-in->pressed[ACT_UP];
    if (delta) {
        s->nudge=50;
        s->select=(s->select+delta+s->choices)%s->choices;
        ev_push(ev,EV_TURN,0,0,0);
    }
    if (!in->pressed[ACT_A]) return;
    int card=s->offer[s->select];
    upgrade(s,card);
    s->picking=0;
    s->reaction=80;
    s->immune=(int)fmaxf(s->immune,60);
    s->sound_wait=0;
    cue(s,ev,EV_BONUS);
}

static int nearest(const Survivors *s, SvPoint pos, float range, int except) {
    int id=-1;
    float best=range*range;
    for (int i=0;i<s->foes;i++) {
        const SvFoe *f=s->foe+i;
        if (f->hp<=0 || f->serial==except) continue;
        float d=distance2(f->pos,pos);
        if (d<best) { id=i; best=d; }
    }
    return id;
}

static void hurt(Survivors *s, SvFoe *f, float damage, SvPoint push, Events *ev) {
    if (f->hp<=0) return;
    // Combine successive ticks of the same burn or shove into one readable total.
    SvNumber *n=NULL;
    for (int i=0;i<SV_NUMBERS;i++)
        if (s->number[i].serial==f->serial && s->clock-s->number[i].age<18) {
            n=&s->number[i];
            break;
        }
    if (!n) {
        n=&s->number[s->next_number++%SV_NUMBERS];
        *n=(SvNumber){.serial=f->serial,.age=s->clock};
    }
    n->pos=sv_add(f->pos,(SvPoint){0,-f->radius});
    n->total+=damage;
    float applied=fminf(f->hp,damage);
    s->dealt+=applied;
    if (f->kind==SV_MINI || f->kind==SV_BOSS || f->kind==SV_TANK) s->elite+=applied;
    f->hp-=damage;
    f->hurt=13;
    if (f->kind!=SV_BOSS && f->kind!=SV_MINI) {
        // Glancing blows still separate a target from its neighbors. Armor absorbs recoil.
        SvPoint impulse=sv_mul(sv_unit(sv_sub(f->pos,s->pos)),98);
        f->kick=sv_add(f->kick,sv_mul(sv_add(push,impulse),f->kind==SV_TANK?.43f:1));
    }
    if (f->hp<=0) {
        if (s->flashes<SV_FLASHES) {
            flash(s,SV_SPARK,f->pos,f->kick,f->radius,f->kind==SV_BOSS?94:32);
            s->flash[s->flashes-1].species=f->kind==SV_MITE?f->brood:2+(int)f->kind;
        }
        if (f->kind==SV_BOSS) flash(s,SV_ARRIVAL,f->pos,ZERO,302,91);
        cue(s,ev,EV_HIT);
    }
}

static void damage(Survivors *s, Events *ev, int amount) {
    if (s->immune || s->hop || s->outcome) return;
    // A forgiving opening while the first few weapons come online.
    if (s->stage<2 && s->hp<=70) amount=(int)fmaxf(1,amount*(s->stage?.72f:.47f));
    s->taken+=amount;
    s->hp-=amount;
    if (s->rank[SV_SOUL+SV_FIRE]) {
        flash(s,SV_POP,s->pos,ZERO,170,45);
        for (int i=0;i<s->foes;i++) if (distance2(s->foe[i].pos,s->pos)<170*170)
            hurt(s,s->foe+i,38,ZERO,ev);
    }
    if (s->hp<=0 && s->rank[SV_SOUL+SV_CODE] && !s->rescue) {
        s->hp=30;
        s->rescue=1;
        s->pos=s->path[(s->clock+SV_MEMORY-120)%SV_MEMORY];
        flash(s,SV_HEAL,s->pos,ZERO,64,68);
    }
    s->immune=124-s->stage*8;
    if (!s->stage && s->hp<70) s->immune+=42;
    s->still=s->chord=0;
    if (s->letters) s->letters--;
    flash(s,SV_HIT,s->pos,ZERO,80,38);
    s->sound_wait=0;
    cue(s,ev,EV_BREAK);
    if (s->hp<=0) {
        s->outcome=-1;
        s->hp=0;
        cue(s,ev,EV_DIE);
    }
}

static void shoot(Survivors *s, SvPattern kind, SvPoint p, SvPoint v, float r, float power, int life, int pierce) {
    if (s->shots>=SV_SHOTS) return;
    s->shot[s->shots++]=(SvShot){p,v,r,power,life,0,pierce,-1,kind,s->head};
}

static void fan(Survivors *s, SvPoint origin, SvPoint dir, float length,
                float cosine, float power, float push, Events *ev) {
    for (int i=0;i<s->foes;i++) {
        SvFoe *f=s->foe+i;
        SvPoint d=sv_sub(f->pos,origin);
        float n=sqrtf(sv_sq(d));
        if (n>length+f->radius || dot(dir,d)+f->radius<n*cosine) continue;
        float scale=s->head==SV_CATS && s->rank[SV_HEAD]>=3 && dot(dir,d)>.94f*n ? 2 : 1;
        hurt(s,f,power*scale,sv_mul(sv_unit(d),push),ev);
    }
}

static void type_letter(Survivors *s, int target, float power, Events *ev) {
    SvFoe *f=&s->foe[target];
    const char *word=sv_words[s->word];
    f->mark=word[s->letters++];
    flash(s,SV_LINK,s->pos,f->pos,1,23);
    hurt(s,f,11*power,ZERO,ev);
    if (word[s->letters]) return;
    for (int i=0;i<s->foes;i++) {
        SvFoe *other=s->foe+i;
        if (other->mark || distance2(f->pos,other->pos)<147*147 || (s->rank[SV_HEAD]==5 && fabsf(other->pos.x-f->pos.x)<56)) {
            hurt(s,other,16*power,ZERO,ev);
            flash(s,SV_POP,other->pos,ZERO,38,32);
            other->mark=0;
        }
    }
    flash(s,SV_POP,f->pos,ZERO,108,28);
    if (s->rank[SV_HEAD]==5) flash(s,SV_SHARD,f->pos,ZERO,56,34);
    s->letters=0;
    s->word=(s->word+1)%4;
}

static void cast(Survivors *s, int target, Events *ev) {
    static const int interval[]={116,68,114,31,75,60,59,63};
    int level=s->rank[SV_HEAD];
    float power=1+.22f*(level-1), reach=1+.055f*(level-1);
    SvPoint p=s->pos, dir=sv_unit(sv_sub(s->foe[target].pos,p));
    s->aim=dir;
    s->cast=24;
    s->reload=(int)(interval[s->head]/(1+.09f*(level-1)));
    s->volley++;
    switch (s->head) {
    case SV_RING:
        shoot(s,SV_WAVE,p,ZERO,174*reach,11*power,84,++s->next_serial);
        if (level>=3) s->return_ring=46;
        break;
    case SV_FIRE:
        for (int j=-1;j<=1;j++) {
            SvPoint a=rotate(dir,.35f*j);
            shoot(s,SV_BOLT,p,sv_mul(a,580*reach),21,12*power,s->still>45?57:43,5);
            shoot(s,SV_ZONE,shift(p,a,138),ZERO,46,5*power,144,0);
        }
        break;
    case SV_FOG: {
        SvPoint center=shift(p,dir,65);
        shoot(s,SV_ZONE,center,sv_mul(s->velocity,.18f),119*reach,6*power,level==5?480:288,0);
        break;
    }
    case SV_CODE:
        type_letter(s,target,power,ev);
        if (level>=3) {
            int second=nearest(s,p,460,s->foe[target].serial);
            if (second>=0) type_letter(s,second,power,ev);
        }
        break;
    case SV_SUN:
        for (int side=-1;side<=1;side+=2)
            shoot(s,SV_BOLT,p,(SvPoint){side*950,0},45,21*power,level>=3?112:56,++s->next_serial);
        break;
    case SV_CATS: {
        bool burst=level==5 && s->volley%8==0;
        float r=240*(1+.08f*s->chord);
        fan(s,p,dir,r,burst?-1:.7f,12*power,220,ev);
        flash(s,burst?SV_POP:SV_FAN,p,dir,r,43);
        break;
    }
    case SV_MULLET:
        // A memo reaches everybody standing near the addressee.
        fan(s,s->foe[target].pos,ZERO,105,-1,16*power,135,ev);
        flash(s,SV_POP,s->foe[target].pos,ZERO,105,35);
        shoot(s,SV_BOLT,p,sv_mul(dir,815),26,30*power,106,4);
        break;
    case SV_PRISM:
        for (int i=0; i<=(level>=3?3:2); i++) {
            SvPoint echo=s->path[(s->clock+SV_MEMORY-i*42)%SV_MEMORY];
            int j=nearest(s,echo,580,0);
            if (j<0) continue;
            SvPoint v=sv_mul(sv_unit(sv_sub(s->foe[j].pos,echo)),735);
            shoot(s,SV_BOLT,echo,v,23,16*power,108,6);
        }
        break;
    default: break;
    }
    cue(s,ev,EV_CAST);
}

static void line_hit(Survivors *s, SvPoint p, SvPoint end, float width, float power, Events *ev) {
    SvPoint d=sv_sub(end,p);
    for (int i=0;i<s->foes;i++) {
        SvFoe *f=s->foe+i;
        float t=clampf(dot(sv_sub(f->pos,p),d)/fmaxf(1,sv_sq(d)),0,1);
        if (distance2(f->pos,shift(p,d,t))<(width+f->radius)*(width+f->radius))
            hurt(s,f,power,ZERO,ev);
    }
}

// The geometry in the effects queue is also used for collision. A cast can
// land several beats after it starts without a separate particle simulation.
static void effect(Survivors *s,int id,SvPoint a,SvPoint b,float size,int duration) {
    if(s->flashes>=SV_FLASHES) return;
    flash(s,SV_COMBINED,a,b,size,duration);
    s->flash[s->flashes-1].species=id;
}

static void combined(Survivors *s,int target,Events *ev) {
    SvPoint p=s->pos;
    if (s->fused&(1<<SV_TETHER)) {
        float reach=173+44*sinf(s->clock*.033f);
        SvPoint tip=shift(p,sv_axis(s->clock*.072f),reach);
        if (!(s->clock%5)) {
            line_hit(s,p,tip,13,5+1.8f*s->tether_rank,ev);
            fan(s,tip,ZERO,32,-1,16+5*s->tether_rank,60,ev);
        }
        effect(s,SV_TETHER,p,tip,20,1);
    }
    if (!(s->fused&(1<<s->head))) return;
    int id=s->head,age=s->fusion_age;
    // Calibrated against the same two weapons on dense and scattered waves.
    static const float strength[]={1.18f,.53f,1.07f,1.32f,2.3f,.69f,1.21f,.61f};
    float power=strength[id]*(1+.19f*(s->rank[SV_HEAD]-2));
    if (!age) {
        if (target<0) return;
        if (id==SV_FIRE || id==SV_MULLET) {
            for(int j=0;j<s->foes;j++) if(s->foe[j].hp>s->foe[target].hp &&
                distance2(p,s->foe[j].pos)<530*530) target=j;
        }
        s->focus=s->foe[target].pos;
        s->aim=sv_unit(sv_sub(s->focus,p));
        s->from=p;
        s->cast=24;
        s->volley++;
        s->last_hit=0;
        cue(s,ev,EV_CAST);
    }
    SvPoint q=s->focus,d=s->aim;
    static const int period[]={112,86,110,90,100,98,110,98};
    s->fusion_age=(age+1)%period[id];
    switch(id) {
    case SV_RING: {
        float angle=2*TAU*age/period[id];
        SvPoint v=sv_axis(angle),a=shift(p,v,-202),b=shift(p,v,202);
        effect(s,id,a,b,10,1);
        if (!(age%4)) line_hit(s,a,b,26,11*power,ev);
        if (!(age%28)) for(int j=-1;j<=1;j+=2)
            shoot(s,SV_BOLT,shift(p,v,110*j),sv_mul(v,490*j),29,22*power,70,12);
        break;
    }
    case SV_FIRE:
        if (!age) effect(s,id,shift(q,(SvPoint){.28f,-1},248),q,0,18);
        if (age==18) {
            fan(s,q,ZERO,169,-1,54*power,110,ev);
            effect(s,id,q,q,169,39);
            for(int j=0;j<12;j++) {
                SvPoint v=sv_axis(j*TAU/12);
                shoot(s,SV_BOLT,q,sv_mul(v,530),18,17*power,69,5);
                if (!(j%2)) shoot(s,SV_ZONE,shift(q,v,128),ZERO,47,7*power,130,0);
            }
        }
        break;
    case SV_FOG:
        if (!age) for(int j=-1;j<=1;j+=2) {
            SvPoint beam=rotate(d,j*.69f),mid=shift(p,d,89);
            SvPoint a=shift(mid,beam,-295),b=shift(mid,beam,340);
            effect(s,id,a,b,0,55);
            for(int n=0;n<7;n++) shoot(s,SV_ZONE,shift(a,beam,106*n),ZERO,74,9*power,165,0);
        }
        break;
    case SV_CODE: case SV_CATS:
        if (id==SV_CODE && age%14==10) {
            line_hit(s,s->erase,s->from,40,17*power,ev);
            effect(s,id,s->erase,s->from,0,10);
        }
        if (!(age%14)) {
            int i=nearest(s,s->from,410,s->last_hit);
            if (i<0) { s->erase=s->from=p; break; }
            SvPoint end=s->foe[i].pos;
            s->last_hit=s->foe[i].serial;
            effect(s,id,s->from,end,id==SV_CATS?123:84,19);
            s->erase=s->from;
            if(id==SV_CATS) line_hit(s,s->from,end,16,17*power,ev);
            fan(s,end,ZERO,id==SV_CATS?123:84,-1,(id==SV_CATS?18:20)*power,95,ev);
            s->from=end;
        }
        break;
    case SV_SUN: {
        float y=(age<50?age:100-age)*10-250;
        for(int j=-1;j<=1;j+=2) {
            SvPoint a={p.x-640,p.y+y+j*67},b={p.x+640,a.y};
            effect(s,id,a,b,j==1?1:0,1);
            if (!(age%8)) line_hit(s,a,b,24,16*power,ev);
        }
        break;
    }
    case SV_MULLET:
        if (!age) effect(s,id,q,q,215,64);
        if (age<60 && !(age%8)) for(int j=0;j<s->foes;j++) {
            SvFoe *f=s->foe+j;
            if (f->kind!=SV_BOSS && distance2(f->pos,q)<215*215) {
                f->pos=shift(f->pos,sv_sub(q,f->pos),.21f);
                f->slow=85;
            }
        }
        if (age==12 || age==60) fan(s,q,ZERO,224,-1,41*power,65,ev);
        break;
    case SV_PRISM:
        if (!age) for(int n=0;n<4;n++) {
            SvPoint past=s->path[(s->clock+SV_MEMORY-n*31)%SV_MEMORY];
            for(int j=-1;j<=1;j+=2) {
                SvPoint v=rotate(d,j*(.25f+.37f*n));
                shoot(s,SV_PLANE,past,sv_mul(v,770),25,18*power,137,++s->next_serial);
                effect(s,id,past,shift(past,v,138),0,30);
            }
        }
        break;
    default: break;
    }
}


static void arsenal(Survivors *s, Events *ev) {
    int *rank=s->rank;
    SvPoint p=s->pos;
    int id=nearest(s,p,s->head==SV_CODE?460:610,0);
    TICK(s->reload); TICK(s->cast); TICK(s->swipe); TICK(s->plane);
    TICK(s->sack); TICK(s->ladder); TICK(s->lure); TICK(s->decoy); TICK(s->shield);
    bool evolved=(s->fused&(1<<s->head))!=0;
    if(s->fused) combined(s,id,ev);
    if (s->return_ring && !--s->return_ring)
        shoot(s,SV_WAVE,p,ZERO,137,12,78,++s->next_serial);
    if (!evolved && s->head==SV_FIRE && rank[SV_HEAD]>=3) {
        if (!s->still && s->clock%24==0) shoot(s,SV_ZONE,p,ZERO,56,7,186,0);
        if (s->still==14 && rank[SV_HEAD]==5) for (int i=0;i<s->shots;i++) {
            SvShot *a=&s->shot[i];
            if (a->kind==SV_ZONE) {
                fan(s,a->pos,ZERO,83,-1,24,0,ev);
                flash(s,SV_POP,a->pos,ZERO,83,30);
                a->life=1;
            }
        }
    }
    if (!evolved && s->head==SV_MULLET) {
        if (!s->swipe && id>=0) {
            SvPoint back=sv_mul(s->face,-1);
            fan(s,p,back,181,.03f,23+4*rank[SV_HEAD],120,ev);
            flash(s,SV_FAN,p,back,181,40);
            s->swipe=149;
        }
        if (!(s->clock%(20*HZ))) {
            float reach=rank[SV_HEAD]>=3?320:240;
            for (int i=0;i<s->foes;i++) if (distance2(s->foe[i].pos,p)<reach*reach) s->foe[i].hold=144;
            flash(s,SV_CALL,p,ZERO,reach,80);
        }
    }
    if (s->silk) {
        s->silk--;
        SvPoint end=shift(s->trail,s->board,SV_DASH_RANGE);
        if (!(s->silk%18) && rank[SV_SOUL+SV_RING]) line_hit(s,s->trail,end,30,16,ev);
        if (rank[SV_SOUL+SV_FOG]) for (int i=0;i<s->foes;i++) {
            SvPoint d=sv_sub(s->foe[i].pos,s->trail);
            if (distance2(shift(s->trail,s->board,clampf(dot(d,s->board),0,SV_DASH_RANGE)),s->foe[i].pos)<60*60)
                s->foe[i].slow=220;
        }
    }
    TICK(s->pole); TICK(s->pencil); TICK(s->paw); TICK(s->office);
    int last=s->clock%SV_DURATION;
    int bonus=(s->boon && s->world==SV_SUN?70:0)+rank[SV_MUG]*8+(rank[SV_SOUL+SV_SUN] && last>=SV_DURATION-10*HZ?50:0);
    if (s->clock*bonus/100!=(s->clock-1)*bonus/100) {
        TICK(s->reload); TICK(s->sack); TICK(s->ladder); TICK(s->plane); TICK(s->pole); TICK(s->pencil);
    }
    if (id<0) return;
    if ((rank[SV_PENCIL] && !s->pencil) || (rank[SV_SOUL+SV_CATS] && !s->paw)) {
        int big=id;
        for (int j=0;j<s->foes;j++) if (s->foe[j].hp>s->foe[big].hp && distance2(s->foe[j].pos,p)<540*540) big=j;
        SvFoe *f=s->foe+big;
        bool paw=rank[SV_SOUL+SV_CATS] && !s->paw;
        if (paw) s->paw=12*HZ;
        else s->pencil=HZ*2-30*rank[SV_PENCIL];
        flash(s,SV_LINK,shift(f->pos,(SvPoint){.3f,-1},172),f->pos,6,45);
        if (!paw) {
            if (s->head==SV_FIRE) shoot(s,SV_ZONE,f->pos,ZERO,64,6,132,0);
            if (s->head==SV_MULLET && f->kind!=SV_BOSS) f->hold=54;
            fan(s,f->pos,ZERO,107,-1,10+rank[SV_PENCIL]*2,0,ev);
            flash(s,SV_POP,f->pos,ZERO,107,32);
        }
        hurt(s,f,paw?90:36+14*rank[SV_PENCIL],sv_mul(sv_unit(sv_sub(f->pos,p)),820),ev);
    }
    if (rank[SV_SOUL+SV_MULLET] && !s->office) {
        int nearby=0;
        for (int j=0;j<s->foes;j++) nearby+=distance2(p,s->foe[j].pos)<290*290;
        if (nearby>=12) {
            s->office=20*HZ;
            for (int j=0;j<s->foes;j++) s->foe[j].hold=240;
            flash(s,SV_CALL,p,ZERO,290,60);
        }
    }
    if (!evolved && !s->reload) {
        cast(s,id,ev);
        if (s->rank[SV_SOUL+SV_PRISM] && s->volley%5==0) s->double_cast=16;
    } else if (s->double_cast && !--s->double_cast) {
        int timer=s->reload;
        cast(s,id,ev);
        s->volley--;
        s->reload=timer;
    }
    SvPoint aim=sv_unit(sv_sub(s->foe[id].pos,p));
    if (rank[SV_POLE] && !s->pole) {
        SvPoint a=shift(p,aim,-235), b=shift(p,aim,235);
        line_hit(s,a,b,25,13+7*rank[SV_POLE],ev);
        flash(s,SV_LINK,a,b,5,42);
        s->pole=185-27*rank[SV_POLE];
    }
    if (rank[SV_DUCK] && !s->lure) {
        s->lure=(17-3*rank[SV_DUCK])*HZ;
        s->decoy=4*HZ;
        s->duck=p;
    }
    if (rank[SV_PLANE_CARD] && !s->plane) {
        shoot(s,SV_PLANE,p,sv_mul(aim,635),21,8+6*rank[SV_PLANE_CARD],134,++s->next_serial);
        s->plane=305-36*rank[SV_PLANE_CARD];
    }
    if (rank[SV_SACK] && !s->sack) {
        shoot(s,SV_BALL,p,sv_mul(aim,700),18,10+6*rank[SV_SACK],220,s->head==SV_CATS?9:7);
        s->sack=192-38*rank[SV_SACK];
    }
    if (rank[SV_LADDER_CARD] && !s->ladder) {
        SvPoint end=shift(p,aim,s->head==SV_SUN?660:480);
        line_hit(s,p,end,52,32+12*rank[SV_LADDER_CARD],ev);
        flash(s,SV_LADDER,p,end,44,64);
        s->ladder=HZ*4-47*rank[SV_LADDER_CARD];
    }
}

static void projectiles(Survivors *s, Events *ev) {
    for (int i=s->shots-1;i>=0;i--) {
        SvShot *b=&s->shot[i];
        if (s->freeze && b->kind==SV_HOSTILE) continue;
        bool plane=b->kind==SV_PLANE;
        bool sun=b->kind==SV_BOLT && b->head==SV_SUN;
        bool wave=b->kind==SV_WAVE;
        bool pool=b->kind==SV_ZONE;
        int half=(b->life+b->age)/2;
        b->age++;
        b->life--;
        if (plane && b->age>half) b->vel=sv_mul(sv_unit(sv_sub(s->pos,b->pos)),810);
        if (sun && b->age==57) b->vel.x*=-1;
        if (wave) b->pos=s->pos;
        else b->pos=shift(b->pos,b->vel,1.f/HZ);
        if (plane && b->age>half && distance2(b->pos,s->pos)<15*15) b->life=0;
        if (b->kind==SV_HOSTILE) {
            if (distance2(b->pos,s->pos)<(b->radius+11)*(b->radius+11)) {
                if (s->rank[SV_UMBRELLA] && !s->shield) {
                    s->shield=5*HZ;
                    flash(s,SV_POP,s->pos,ZERO,65,36);
                } else damage(s,ev,7+s->stage);
                b->life=0;
            }
        } else if (!pool || b->age%54==1) {
            for (int j=0;j<s->foes;j++) {
                SvFoe *f=s->foe+j;
                if (f->hp<=0 || f->serial==b->last) continue;
                SvPoint d=sv_sub(f->pos,b->pos);
                float r=b->radius+f->radius;
                if (sv_sq(d)>r*r) continue;
                if (wave) {
                    float front=b->radius*(1-fabsf(1-b->age/(float)half));
                    int *stamp=&f->wave[half==42], leg=b->pierce*(b->age<=half?1:-1);
                    if (*stamp==leg || fabsf(sqrtf(sv_sq(d))-front)>f->radius+6) continue;
                    *stamp=leg;
                    if (s->rank[SV_HEAD]==5 && f->wave[half!=42]) {
                        hurt(s,f,f->kind==SV_MITE?9:3,ZERO,ev);
                        flash(s,SV_LINK,s->pos,f->pos,2,15);
                    }
                } else if (sun || plane) {
                    int *stamp=plane?&f->beam:&f->pass;
                    int leg=b->pierce*((plane?b->age>half:b->age>56)?-1:1);
                    if (*stamp==leg) continue;
                    *stamp=leg;
                } else if (pool) {
                    if (s->head==SV_FOG) {
                        f->slow=156;
                        if((s->fused&(1<<SV_FOG)) && f->kind!=SV_BOSS) f->hold=54;
                        if (!(s->fused&(1<<SV_FOG)) && ++f->frost==3) {
                            f->frost=0;
                            flash(s,SV_POP,f->pos,ZERO,48,30);
                            hurt(s,f,10,ZERO,ev);
                            if (s->rank[SV_HEAD]>=3) for (int k=0;k<4;k++)
                                shoot(s,SV_BOLT,f->pos,sv_mul(sv_axis(k*TAU/4),410),9,7,48,2);
                        }
                    }
                } else {
                    b->last=f->serial;
                    if (!--b->pierce) b->life=0;
                    if (b->kind==SV_BALL && b->life) {
                        int next=nearest(s,b->pos,s->rank[SV_POLE]?510:330,b->last);
                        if (next>=0) b->vel=sv_mul(sv_unit(sv_sub(s->foe[next].pos,b->pos)),720);
                        else b->life=0;
                    }
                }
                // The ring sweeps light crowds on both passes. Plating
                // absorbs most of it, leaving a job for focused weapons.
                bool armored=f->kind==SV_BOSS || f->kind==SV_MINI || f->kind==SV_TANK;
                float power=b->damage;
                if (wave && armored) power*=.44f;
                if (pool && b->head==SV_FIRE && armored) power*=1.8f;
                hurt(s,f,power,sv_mul(sv_unit(d),pool?0:44),ev);
                if (!b->life) break;
            }
        }
        if (b->life<=0) *b=s->shot[--s->shots];
    }
}

static void move(Survivors *s, const Input *in, Events *ev) {
    SvPoint d={in->held[ACT_RIGHT]-in->held[ACT_LEFT],in->held[ACT_DOWN]-in->held[ACT_UP]};
    if (in->stick_x || in->stick_y) d=(SvPoint){in->stick_x,in->stick_y};
    d=sv_unit(d);
    bool moving=sv_sq(d)>.1f;
    if (moving) s->face=d;
    TICK(s->safe);
    if (s->hp==s->maxhp) s->regen=0;
    else if ((s->regen+=s->rank[SV_REGEN])>=3*HZ) {
        s->regen-=3*HZ;
        s->hp++;
        flash(s,SV_HEAL,s->pos,ZERO,28,48);
    }
    TICK(s->immune); TICK(s->cooldown); TICK(s->sticky); TICK(s->reaction);
    if (in->pressed[ACT_A] && !s->cooldown) {
        s->hop=SV_DASH;
        s->cooldown=sv_cooldown(s);
        s->board=s->face;
        if (s->rank[SV_SOUL+SV_RING] || s->rank[SV_SOUL+SV_FOG]) { s->trail=s->pos; s->silk=2*HZ; }
        s->safe=SV_SAFE;
        if (s->immune<SV_SAFE) s->immune=SV_SAFE;
        if (s->head==SV_PRISM && s->rank[SV_HEAD]==5) for (int i=1;i<=3;i++) {
            SvPoint past=s->path[(s->clock+SV_MEMORY-42*i)%SV_MEMORY];
            line_hit(s,past,s->pos,38,28,ev);
            flash(s,SV_LINK,past,s->pos,4,33);
        }
        s->sound_wait=0;
        cue(s,ev,EV_FLIP);
    }
    s->still=moving || s->hop ? 0 : s->still+1;
    bool rest=s->still>=2*HZ && nearest(s,s->pos,220,0)<0;
    if (rest && !s->sitting && s->rank[SV_CHAIR]) {
        fan(s,s->pos,ZERO,360,-1,14,660,ev);
        flash(s,SV_POP,s->pos,ZERO,360,62);
    }
    s->sitting=rest;
    if (rest && s->hp<s->maxhp && s->still%(s->rank[SV_CHAIR]?20:40)==0) {
        s->hp++;
        flash(s,SV_HEAL,s->pos,ZERO,36,64);
    }
    float speed=234*(1+.12f*s->rank[SV_SHOES])*(s->sticky?.79f:1)*(s->rush?2:1);
    SvPoint goal=sv_mul(d,speed);
    s->velocity=shift(s->velocity,sv_sub(goal,s->velocity),moving?.26f:.37f);
    if (s->hop) {
        s->pos=shift(s->pos,s->board,(float)SV_DASH_RANGE/SV_DASH);
        if (s->rank[SV_GRIP]) fan(s,s->pos,ZERO,47,-1,2,110,ev);
        s->hop--;
    } else s->pos=shift(s->pos,s->velocity,1.f/HZ);
    s->step=fmodf(s->step+sqrtf(sv_sq(s->velocity))*.071f/HZ,TAU);
    s->path[s->clock%SV_MEMORY]=s->pos;
}

// Supply props break when struck or dashed through. Their contents stay on
// the floor until collected, even if the gem pool overflows.
static void supply(Survivors *s,SvPoint p,bool prop) {
    if (s->supplies>=SV_SUPPLIES) return;
    SvPower type=(s->supply_cycle++ + s->world)%SV_POWERS;
    s->supply[s->supplies++]=(SvSupply){p,type,prop,0};
}
static void collect(Survivors *s,SvPower type,Events *ev) {
    s->last_power=type;
    s->notice=122;
    s->sound_wait=0;
    cue(s,ev,type==SV_HEART?EV_LIFE:EV_POWER);
    switch(type) {
    case SV_MAGNET:
        for(int i=0;i<s->drops;i++) s->drop[i].pulled=true;
        break;
    case SV_HEART:
        s->hp=(int)fminf(s->maxhp,s->hp+32);
        flash(s,SV_HEAL,s->pos,ZERO,64,52);
        break;
    case SV_SEND:
        // Clear the visible swarm and incoming shots. Bosses take a hit.
        for(int i=0;i<s->foes;i++) {
            SvFoe *f=s->foe+i;
            SvPoint d=sv_sub(f->pos,s->pos);
            if (fabsf(d.x)<770 && fabsf(d.y)<395)
                hurt(s,f,f->kind==SV_BOSS || f->kind==SV_MINI?95:f->hp,ZERO,ev);
        }
        for(int i=s->shots-1;i>=0;i--) if(s->shot[i].kind==SV_HOSTILE)
            s->shot[i]=s->shot[--s->shots];
        break;
    case SV_RUSH: s->rush=5*HZ; break;
    case SV_FREEZE: s->freeze=3*HZ; break;
    default: break;
    }
}
static void supplies(Survivors *s,Events *ev) {
    int t=s->clock%SV_DURATION;
    if (t==6*HZ || t==36*HZ || t==72*HZ)
        supply(s,shift(s->pos,sv_sq(s->face)>.1f?s->face:(SvPoint){1,0},160),true);
    for(int i=s->supplies-1;i>=0;i--) {
        SvSupply *a=s->supply+i;
        float d=distance2(a->pos,s->pos);
        a->age++;
        if (a->prop) {
            bool broken=s->hop && d<55*55;
            if (s->cast==24 && d<165*165) broken=true;
            for (int j=0;j<s->shots && !broken;j++) {
                SvShot *shot=s->shot+j;
                if (shot->kind==SV_HOSTILE) continue;
                float r=shot->radius+22;
                if (distance2(shot->pos,a->pos)<r*r) broken=true;
            }
            if (!broken) continue;
            a->prop=false;
            a->age=0;
            flash(s,SV_POP,a->pos,ZERO,48,32);
            cue(s,ev,EV_BREAK);
        } else if (d<43*43 && a->age>=12) {
            collect(s,a->type,ev);
            *a=s->supply[--s->supplies];
        }
    }
}

static void pickups(Survivors *s, Events *ev) {
    for (int i=s->foes-1;i>=0;i--) {
        SvFoe f=s->foe[i];
        if (f.hp>0) continue;
        s->foe[i]=s->foe[--s->foes];
        bool boss=f.kind==SV_BOSS;
        bool mini=f.kind==SV_MINI;
        int worth=boss?12:mini?8:f.kind==SV_TANK?3:1;
        s->kills++;
        s->stage_kills++;
        s->score+=(12+s->stage*2)*worth;
        if (mini) {
            s->treasure=true;
            s->chest=f.pos;
            s->hp=(int)fminf(s->maxhp,s->hp+10);
            flash(s,SV_HEAL,s->pos,ZERO,48,62);
            cue(s,ev,EV_BONUS);
        }
        if (boss) {
            s->boss=false;
            s->hp=(int)fminf(s->maxhp,s->hp+16);
            for (int j=0;j<s->drops;j++) s->drop[j].pulled=true;
            cue(s,ev,EV_BUST);
        }
        if ((f.kind==SV_TANK || f.kind==SV_ORBIT) && !s->supply_wait && !(f.serial%7)) {
            supply(s,f.pos,false);
            s->supply_wait=22*HZ;
        }
        if (f.kind==SV_TANK) {
            spawn(s,SV_MITE,shift(f.pos,(SvPoint){1,0},-19));
            spawn(s,SV_MITE,shift(f.pos,(SvPoint){1,0},19));
        }
        // In a surge, a cluster shares one gem. Kills always earn full points.
        if (!boss && !mini && s->wave>=2 && f.serial%(s->wave==2?2:4)) continue;
        if (s->drops>=SV_DROPS) s->drop[0]=s->drop[--s->drops];
        bool rare=!s->surprise && s->kills>12 && !rng_int(&s->loot,90);
        if (rare) s->surprise=true;
        s->drop[s->drops++]=(SvDrop){f.pos,rare?-1:worth,boss || mini};
    }
    float range=125*(1+.35f*s->rank[SV_WIND]);
    for (int i=s->drops-1;i>=0;i--) {
        SvDrop *d=&s->drop[i];
        float dist=distance2(s->pos,d->pos);
        if (dist<range*range) d->pulled=true;
        if (d->pulled) {
            if (dist<21*21) {
                if (d->value<0) {
                    s->hp=(int)fminf(s->maxhp,s->hp+28);
                    flash(s,SV_HEAL,s->pos,ZERO,63,75);
                    cue(s,ev,EV_LIFE);
                } else {
                    s->xp+=d->value;
                    if (!(s->clock%3) || d->value>1)
                        flash(s,SV_GLINT,s->pos,sv_unit(sv_sub(d->pos,s->pos)),d->value>1?48:32,27);
                    if (s->cast>8 && s->chord<5) s->chord++;
                    cue(s,ev,EV_EAT);
                }
                *d=s->drop[--s->drops];
            } else d->pos=shift(d->pos,sv_unit(sv_sub(s->pos,d->pos)),7);
        } else if (dist>1450*1450) *d=s->drop[--s->drops];
    }
    if (s->treasure && distance2(s->chest,s->pos)<48*48) open_chest(s,ev);
    else if (s->xp>=sv_need(s)) offer(s,ev);
}

// Spawn just beyond a 2:1 view, leaving broad gaps between fronts.
static void director(Survivors *s, Events *ev) {
    int wave=sv_wave(s->clock);
    if (s->wave!=wave) {
        s->wave=wave;
        s->chime=s->clock;
        if (wave==3) {
            spawn(s,SV_MINI,shift(s->pos,(SvPoint){0,1},425));
            flash(s,SV_ARRIVAL,s->foe[s->foes-1].pos,ZERO,220,96);
            cue(s,ev,EV_POWER);
        }
        if (wave==4) {
            if (s->foes==SV_FOES) s->foes--;
            s->boss=true;
            spawn(s,SV_BOSS,shift(s->pos,(SvPoint){1,0},525));
            s->slamming=true;
            s->next_fan=210;
            flash(s,SV_ARRIVAL,s->foe[s->foes-1].pos,ZERO,350,124);
            cue(s,ev,EV_POWER);
        }
    }
    if (s->wave==4 && s->clock%SV_DURATION<83*HZ+SV_ENTRY) return;
    if (s->spawn_wait>0) { s->spawn_wait--; return; }
    int local=s->clock%SV_DURATION;
    float pressure=clampf((local/HZ-8)/67.f,0,1);
    // A few scouts, then flanking groups. In the last thirty seconds broad
    // crescents alternate with short gaps so the player can thread a way out.
    int count=wave==1?1:wave==2?3:local<68*HZ?6:11;
    int period=wave==1?38:wave==2?34:local<68*HZ?29:26;
    s->spawn_wait=(int)fmaxf(11,period-s->stage*1.45f-5*pressure-2*sinf(local*.003f));
    if (local>8*HZ && wave==1 && !(s->spawned%12)) count=4;
    if (local>74*HZ && (local/HZ)%6==3) count+=6;
    float a=rng_range(&s->spawn,0,TAU);
    if (s->clock<6*HZ) a=rng_range(&s->spawn,-1.2f,1.2f);
    else if (wave>=3) {
        // Rotate the open lane instead of sealing the whole perimeter at once.
        float gap=local*.0016f+s->formation*2.1f;
        if (s->formation==1) a=s->spawned*.19f;
        if (s->formation==2) a=(s->spawned%2)*TAU/2+rng_range(&s->spawn,-.74f,.74f);
        if (cosf(a-gap)>.89f) a+=1.25f;
    }
    int limit=wave==1?65:wave==2?112:local<68*HZ?164:262;
    limit+=s->stage*22;
    // A brood enters together. Files queue behind a narrow front, fliers
    // fan out and the stampede takes the original broad approach.
    int brood=(s->spawned/(count==1?5:count))%3;
    for (int j=0;j<count && s->foes<limit;j++) {
        SvPoint d=sv_axis(a+(j-count*.5f)*.084f);
        float range=fminf(810/(fabsf(d.x)+.001f),422/(fabsf(d.y)+.001f));
        SvKind k=SV_MITE;
        if (wave>=2 && s->spawned%43==8) k=SV_ORBIT;
        else if (wave>=2 && s->spawned%13==4) k=SV_WEAVER;
        else if (wave>=3 && s->spawned%19==3) k=SV_DART;
        else if (wave>=2 && s->spawned%17==6) k=SV_TANK;
        else if (wave>=2 && s->spawned%11==2) k=SV_NOTE;
        if (k==SV_MITE && wave>=2) {
            if (brood==1) {
                d=sv_axis(a+(j%2?-.022f:.022f));
                range=fminf(810/(fabsf(d.x)+.001f),422/(fabsf(d.y)+.001f))+20*(j%9);
            } else if (brood==2) range+=33*(j%3);
        }
        spawn(s,k,shift(s->pos,d,range));
        if (k==SV_MITE) s->foe[s->foes-1].brood=brood;
        s->spawned++;
    }
}

static void barrage(Survivors *s, SvFoe *f) {
    SvPoint d=f->aim;
    int n=9+s->stage;
    if (s->world==SV_MULLET) {
        for (int i=2;i<18;i++) spawn(s,SV_MITE,shift(s->pos,sv_axis(i*TAU/19),300));
        return;
    }
    if (s->world==SV_FOG || s->world==SV_SUN) {
        for (int j=-7;j<=7;j++) {
            if (j==-3 || j==3) continue;
            bool ice=s->world==SV_FOG;
            SvPoint origin=sv_add(s->pos,ice?(SvPoint){-490,j*49}:(SvPoint){j*58,-363});
            shoot(s,SV_HOSTILE,origin,ice?(SvPoint){238,0}:(SvPoint){0,211},14,0,490,0);
        }
        return;
    }
    if (s->world==SV_CODE) {
        for (int j=-5;j<=5;j++) if (j!=1) for (int k=-1;k<=1;k+=2) {
            shoot(s,SV_HOSTILE,sv_add(s->pos,(SvPoint){j*49,k*327}), (SvPoint){0,-k*179},11,0,410,0);
        }
        return;
    }
    for (int i=0;i<n;i++) {
        float angle=(i-(n-1)*.5f)*.22f;
        if (i==2 || i==n-3) continue;
        if (s->world==SV_RING || s->world==SV_CATS) angle=TAU*i/n;
        if (s->world==SV_PRISM) angle=TAU*i/n+f->age*.17f;
        SvPoint dir=rotate(d,angle);

        shoot(s,SV_HOSTILE,f->pos,sv_mul(dir,185+s->stage*7),11,0,340,0);
    }
}

// Local broad phase. Only push pairs sharing a cell or a neighboring cell.
static void separate(Survivors *s) {
    enum { GRID=38 };
    int first[GRID*GRID]={0}, next[SV_FOES];
    for (int i=0;i<s->foes;i++) {
        SvFoe *a=s->foe+i;
        SvPoint p=sv_sub(a->pos,s->pos);
        int x=(int)clampf(GRID/2+p.x/64,1,GRID-2);
        int y=(int)clampf(GRID/2+p.y/64,1,GRID-2);
        int cell=y*GRID+x;
        for (int u=-1;u<=1;u++) for (int v=-1;v<=1;v++) {
            for (int k=first[cell+u*GRID+v];k;k=next[k-1]) {
                SvFoe *b=s->foe+k-1;
                SvPoint d=sv_sub(a->pos,b->pos);
                float r=a->radius+b->radius+4, sq=sv_sq(d);
                if (sq>=r*r) continue;
                float dist=sqrtf(sq);
                SvPoint push=dist<.01f?(SvPoint){1,0}:sv_mul(d,.16f*(r-dist)/dist);
                if (a->kind!=SV_BOSS) a->pos=sv_add(a->pos,push);
                if (b->kind!=SV_BOSS) b->pos=sv_sub(b->pos,push);
            }
        }
        next[i]=first[cell];
        first[cell]=i+1;
    }
}

static void swarm(Survivors *s, Events *ev) {
    int rushes=0;
    int guardian=sv_boss(s);
    bool entering=guardian>=0 && s->foe[guardian].age<SV_ENTRY;
    SvPoint bait=s->decoy?s->duck:s->pos;
    if (s->head==SV_FOG && s->rank[SV_HEAD]==5 && !s->decoy)
        for (int j=0;j<s->shots;j++) if (s->shot[j].kind==SV_ZONE) { bait=s->shot[j].pos; break; }
    for (int i=0;i<s->foes;i++) rushes+=s->foe[i].kind==SV_DART && s->foe[i].action>0;
    for (int i=s->foes-1;i>=0;i--) {
        SvFoe *f=s->foe+i;
        bool boss=f->kind==SV_BOSS;
        TICK(f->hurt); TICK(f->slow);
        if (f->hold) {
            if (!--f->hold && !boss && s->head==SV_MULLET && s->rank[SV_HEAD]==5) hurt(s,f,f->hp,ZERO,ev);
            continue;
        }
        if (f->hp<=0) continue;
        f->age++;
        TICK(f->birth); TICK(f->recovery);
        float dist=distance2(s->pos,f->pos);
        if (dist>1080*1080) {
            if (!boss && f->kind!=SV_MINI) { *f=s->foe[--s->foes]; continue; }
            f->pos=shift(s->pos,sv_unit(sv_sub(f->pos,s->pos)),555);
        }
        SvPoint d=sv_unit(sv_sub(boss?s->pos:bait,f->pos));
        float speed=(f->kind==SV_TANK?68:f->kind==SV_NOTE?133:f->kind==SV_DART?179:97)+s->stage*8;
        if (boss) {
            int warning=s->slamming?SV_WINDUP:84;
            speed=dist<260*260?42:175;
            if (s->next_fan>warning) f->aim=d;
            else speed=0;
            if (--s->next_fan==SV_WINDUP && s->slamming) s->slam=s->pos;
            if (!s->next_fan) {
                f->recovery=42;
                if (s->slamming) {
                    if (distance2(s->slam,s->pos)<=SV_SLAM_RADIUS*SV_SLAM_RADIUS)
                        damage(s,ev,15+s->stage);
                    flash(s,SV_ARRIVAL,s->slam,ZERO,SV_SLAM_RADIUS,42);
                    cue(s,ev,EV_POWER);
                } else barrage(s,f);
                s->slamming=!s->slamming;
                s->next_fan=315-s->stage*8;
            }
        } else if (entering) {
            // Give the guardian the floor. Cancel queued rushes and shots.
            f->action=0;
            d=sv_unit(sv_sub(f->pos,s->pos));
            speed=dist<410*410?330:35;
        } else if (f->kind==SV_ORBIT || f->kind==SV_MINI) {
            bool mini=f->kind==SV_MINI;
            // Circle at medium range. Lock the bearing before firing so a sidestep works.
            speed=mini?163:125;
            if (dist<305*305) d=rotate(d,(f->serial%2?1:-1)*(dist<165*165?2.1f:1.24f));
            if (!f->action && dist<420*420 && f->age%(mini?265:416)==96) {
                f->action=72;
                f->aim=sv_unit(sv_sub(bait,f->pos));
            }
            if (f->action) {
                speed=0;
                if (!--f->action) {
                    f->recovery=26;
                    int spread=mini?2:0;
                    for (int j=-spread;j<=spread;j++)
                        shoot(s,SV_HOSTILE,f->pos,sv_mul(rotate(f->aim,j*.46f),mini?114:96),12,0,5*HZ,0);
                }
            }
        } else if (f->kind==SV_WEAVER) {
            // Cut across the player's path in alternating long strides.
            d=rotate(d,sinf(f->age*.044f)*1.06f);
            speed=185+6*s->stage;
        } else if (f->kind==SV_DART) {
            if (!f->action && dist<310*310 && rushes<2 && f->age>105) {
                f->action=146;
                f->aim=sv_unit(sv_sub(s->pos,f->pos));
                rushes++;
            }
            if (f->action) {
                d=f->aim;
                speed=f->action>74?0:580;
                if (!--f->action) { f->age=0; f->recovery=25; }
            }
        } else if (dist>90*90) {
            float phase=f->age*.035f+f->serial;
            switch (s->world) {
            case SV_RING: d=rotate(d,f->serial%2?.36f:-.36f); break;
            case SV_FIRE: speed*=s->clock%126<84?1.52f:.08f; break;
            case SV_FOG:
                if (f->age%108==1 || sv_sq(f->aim)<.1f) f->aim=d;
                d=f->aim;
                speed*=1.28f;
                break;
            case SV_CODE:
                speed*=f->age%30<17?2.26f:0;
                d=fabsf(d.x)>fabsf(d.y)?(SvPoint){copysignf(1,d.x),0}:(SvPoint){0,copysignf(1,d.y)};
                break;
            case SV_SUN: d.y+=.63f*sinf(phase); break;
            case SV_CATS: speed*=s->clock%60<28?2.16f:.16f; break;
            case SV_MULLET:
                if (i && f->serial%5 && !s->decoy && distance2(f->pos,s->foe[i-1].pos)<260*260)
                    d=sv_unit(sv_sub(s->foe[i-1].pos,f->pos));
                break;
            case SV_PRISM: d=rotate(d,((f->age/58)%2?.48f:-.48f)); break;
            default: break;
            }
        }
        if (f->kind==SV_MITE && !entering && dist>120*120) {
            if (f->brood==2) d=rotate(d,.34f*sinf(f->age*.034f+.35f*(f->serial%5)));
            if (f->brood==1 && s->world==SV_FIRE) speed=101+s->stage*8;
        }
        if (f->kind==SV_NOTE && dist>120*120) {
            // Oddities hook in from the flanks and stick to a player they touch.
            d=rotate(d,sinf(f->age*.039f+f->serial)*.97f);
        }
        if (!boss && s->world!=SV_FOG && !f->action) f->aim=d;
        if (f->kind==SV_DART && !f->action) f->aim=d;
        if (f->slow || (s->head==SV_SUN && s->rank[SV_HEAD]==5 && f->pos.y>s->pos.y)) speed*=.59f;
        f->travel+=sqrtf(sv_sq(d))*speed/HZ;
        f->pos=shift(f->pos,sv_add(sv_mul(d,speed),f->kick),1.f/HZ);
        f->kick=sv_mul(f->kick,.956f);
        if (distance2(f->pos,s->pos)<(11+f->radius)*(11+f->radius) && !s->immune && !s->hop) {
            int blow=f->kind==SV_MINI?10:f->kind==SV_TANK?8:f->kind==SV_DART?6:3;
            damage(s,ev,boss?14+s->stage:blow+2*s->stage);
            if (!boss && f->kind!=SV_MINI && f->kind!=SV_ORBIT) f->recovery=26;
            if (f->kind==SV_NOTE) s->sticky=134;
            if (!boss && f->kind!=SV_MINI) f->kick=sv_mul(d,-540);
        }
    }
    separate(s);
    // The guardian spans several grid cells. Keep the crowd outside its armor.
    guardian=sv_boss(s);
    if (guardian>=0) {
        SvFoe *g=s->foe+guardian;
        for (int i=0;i<s->foes;i++) if (i!=guardian) {
            SvFoe *f=s->foe+i;
            SvPoint d=sv_sub(f->pos,g->pos);
            float r=g->radius+f->radius+42;
            if (sv_sq(d)<r*r) f->pos=shift(g->pos,sv_sq(d)<.1f?s->face:sv_unit(d),r);
        }
    }
}

// Two optional stops per Deck. A partial charge decays if the crowd forces you out.
// Both pads close as soon as one pays out, without stopping the wave clock.
static void crossroads(Survivors *s, Events *ev) {
    int time=s->clock%SV_DURATION;
    TICK(s->reward);
    if (time==12*HZ || time==62*HZ) {
        s->window=12*HZ;
        SvPoint offset={265,time==12*HZ?-90:90};
        s->pad[0]=sv_sub(s->pos,offset);
        s->pad[1]=sv_add(s->pos,offset);
        s->charge[0]=s->charge[1]=0;
    }
    if (s->window) {
        s->window--;
        for (int i=0;i<2;i++) {
            if (distance2(s->pos,s->pad[i])>90*90) { TICK(s->charge[i]); continue; }
            if (++s->charge[i]<HZ) continue;
            s->window=0;
            s->score+=250;
            s->reward=2*HZ;
            if (i==0) {
                s->hp=(int)fminf(s->maxhp,s->hp+18);
                flash(s,SV_HEAL,s->pos,ZERO,74,75);
            } else s->boon=8*HZ;
            cue(s,ev,EV_POWER);
            break;
        }
    }
    if (!s->boon) return;
    if (s->boon%HZ==0) {
        switch (s->world) {
        case SV_RING: shoot(s,SV_WAVE,s->pos,ZERO,265,18,78,++s->next_serial); break;
        case SV_FIRE:
            fan(s,s->pos,ZERO,240,-1,30,80,ev);
            flash(s,SV_POP,s->pos,ZERO,240,52);
            break;
        case SV_FOG:
            for (int i=0;i<s->foes;i++) s->foe[i].slow=HZ+1;
            break;
        case SV_CODE:
            for (int i=s->shots-1;i>=0;i--) if (s->shot[i].kind==SV_HOSTILE)
                s->shot[i]=s->shot[--s->shots];
            break;
        case SV_SUN: break; // Faster reloads in arsenal().
        case SV_CATS:
            for (int i=0;i<s->drops;i++) s->drop[i].pulled=true;
            break;
        case SV_MULLET:
            for (int i=0;i<s->foes;i++) if (s->foe[i].kind!=SV_BOSS) s->foe[i].hold=55;
            break;
        case SV_PRISM: {
            SvPoint past=s->path[(s->clock+SV_MEMORY-HZ)%SV_MEMORY];
            fan(s,past,ZERO,220,-1,38,220,ev);
            flash(s,SV_POP,past,ZERO,220,60);
            break;
        }
        default: break;
        }
    }
    s->boon--;
}

static void advance(Survivors *s, Events *ev) {
    s->treasure=false;
    s->supplies=s->rush=s->freeze=s->notice=s->supply_wait=0;
    s->window=s->boon=s->reward=0;
    s->score+=750+50*s->stage;
    s->foes=s->shots=s->drops=s->flashes=0;
    s->boss=false;
    s->transition=0;
    memset(s->number,0,sizeof s->number);
    s->safe=s->decoy=s->hop=s->sticky=s->return_ring=s->cooldown=s->reload=0;
    s->rescue=s->double_cast=s->silk=s->stage_kills=s->spawn_wait=s->spawned=s->still=0;
    s->sitting=false;
    s->hp=(int)fminf(s->maxhp,s->hp+15);
    s->velocity=ZERO;
    s->immune=60;
    s->formation=rng_int(&s->spawn,3);
    cue(s,ev,EV_LEVEL);
    if (s->stage==SV_HEADS-1) {
        s->outcome=1;
        s->score+=5000;
        s->transition=0;
    } else {
        s->gates=1;
        s->gate_choice=0;
    }
}

// Only swap unvisited worlds. The final gate never offers a duplicate.
static void gates(Survivors *s, const Input *in, Events *ev) {
    // Confirm skips the search without committing to a route on the same press.
    if (s->gates<SV_SEARCH && in->pressed[ACT_A]) { s->gates=SV_SEARCH; return; }
    if (s->gates<SV_DOORS) { s->gates++; return; }
    if (s->stage+2<SV_HEADS) {
        if (in->pressed[ACT_LEFT] || in->pressed[ACT_UP]) s->gate_choice=0;
        if (in->pressed[ACT_RIGHT] || in->pressed[ACT_DOWN]) s->gate_choice=1;
    }
    if (!in->pressed[ACT_A]) return;
    int next=++s->stage;
    if (s->gate_choice) {
        SvHead swap=s->route[next];
        s->route[next]=s->route[next+1];
        s->route[next+1]=swap;
    }
    s->world=s->route[next];
    s->wave=1;
    s->transition=84;
    s->gates=0;
    for (int j=0;j<10+s->stage;j++)
        spawn(s,j%5==3?SV_NOTE:SV_MITE,shift(s->pos,sv_axis(j*2.4f),345+j*9));
    ev_push(ev,EV_FLIP,s->pos.x,s->pos.y,0);
}

void sv_tick(Survivors *s, const Input *in, Events *ev) {
    if (s->gates) { gates(s,in,ev); return; }
    if (s->outcome) {
        if (s->outcome>0 && in->pressed[ACT_A] && s->ending<SV_SEARCH) s->ending=SV_SEARCH;
        if (s->ending<300) s->ending++;
        return;
    }
    if (s->opening) {
        if(s->options) {
            if(in->pressed[ACT_LEFT] || in->pressed[ACT_RIGHT] || in->pressed[ACT_UP] || in->pressed[ACT_DOWN])
                s->option_sel^=1;
            if(in->pressed[ACT_A]) fuse(s,s->option[s->option_sel],ev);
            return;
        }
        int n=s->prizes, last=s->reveal?SV_FINALE:sv_land(n,n-1), beat=-1;
        if (in->pressed[ACT_A]) {
            if (s->opening>=last) { s->opening=0; return; }
            s->opening=last;
        } else if (++s->opening>=last+(s->reveal?166:122+26*(n-1))) { s->opening=0; return; }
        int t=s->opening;
        if (t==SV_LEFT_LATCH) beat=1;
        if (t==SV_RIGHT_LATCH) beat=2;
        if (t==SV_BURST) beat=3;
        for(int i=0;i<n;i++) if(t==sv_land(n,i)) beat=4+i;
        if(s->reveal) {
            if(t==245) beat=4;
            if(t==377) beat=5;
            if(t==SV_MERGE) beat=6;
            if(t==SV_FINALE) beat=7;
        }
        if(beat>=0) ev_push(ev,EV_STASH,0,0,(s->reveal?24:8*(n-1))+beat);
        return;
    }
    if (s->picking) { choose(s,in,ev); return; }
    if (s->transition) { s->transition--; return; }
    TICK(s->sound_wait); TICK(s->supply_wait); TICK(s->rush); TICK(s->freeze); TICK(s->notice);
    for (int i=s->flashes-1;i>=0;i--) if (++s->flash[i].age>=s->flash[i].duration)
        s->flash[i]=s->flash[--s->flashes];
    director(s,ev);
    move(s,in,ev);
    crossroads(s,ev);
    arsenal(s,ev);
    supplies(s,ev);
    projectiles(s,ev);
    if (s->outcome) return;
    if (!s->freeze) swarm(s,ev);
    if (s->outcome) return;
    s->clock++;
    if (s->clock%SV_DURATION==0) advance(s,ev);
    else pickups(s,ev);
}

void sv_pilot(const Survivors *s, Input *in) {
    if (s->opening) { in->pressed[ACT_A]=s->options!=0; return; }
    if (s->gates) { in->pressed[ACT_A]=s->gates>=SV_DOORS; return; }
    if (s->picking) {
        static const int value[SV_CARDS]={10,3,9,2,4,8,7,5,6,4,1,7,7,8,10};
        int best=-1, pick=0;
        for (int j=0;j<s->choices;j++) {
            int card=s->offer[j], v=card>=SV_SOUL ? 11 : card==SV_MALLOW && s->hp<60 ? 12 : value[card];
            if (card==sv_partner(s->head) && s->rank[card]<2 && !(s->fused&(1<<s->head))) v=11;
            if (v>best) { best=v; pick=j; }
        }
        if (s->picking>=30) in->pressed[pick==s->select?ACT_A:ACT_RIGHT]=true;
        return;
    }
    SvPoint steer=sv_axis(s->clock*.0085f);
    float best=500*500;
    for (int i=0;i<s->drops;i++) {
        float d=distance2(s->drop[i].pos,s->pos);
        if (!s->drop[i].pulled && d<best) {
            steer=sv_unit(sv_sub(s->drop[i].pos,s->pos));
            best=d;
        }
    }
    for(int i=0;i<s->supplies;i++) {
        const SvSupply *a=s->supply+i;
        float d=distance2(a->pos,s->pos);
        if (d<390*390 && (!a->prop || d<best)) {
            steer=sv_unit(sv_sub(a->pos,s->pos));
            best=d;
        }
    }
    SvPoint repel=ZERO;
    float danger=1000;
    for (int i=0;i<s->foes;i++) {
        const SvFoe *f=&s->foe[i];
        SvPoint d=sv_sub(s->pos,f->pos);
        float dist=sqrtf(sv_sq(d))-f->radius;
        if (dist<danger) danger=dist;
        if (dist<95) repel=shift(repel,sv_unit(d),clampf((95-dist)/59,0,2));
    }
    for (int i=0;i<s->shots;i++) if (s->shot[i].kind==SV_HOSTILE) {
        SvPoint d=sv_sub(s->pos,shift(s->shot[i].pos,s->shot[i].vel,.15f));
        if (sv_sq(d)<43*43) danger=0;
        if (sv_sq(d)<78*78) repel=shift(repel,sv_unit(d),1.6f);
    }
    if (s->window && s->wave==1) {
        SvPoint target=sv_sub(s->pad[s->hp>s->maxhp-18],s->pos);
        steer=sv_sq(target)>45*45?sv_unit(target):ZERO;
    }
    if (s->treasure && distance2(s->chest,s->pos)<800*800)
        steer=sv_unit(sv_sub(s->chest,s->pos));
    if (s->boss && s->slamming && s->next_fan<=SV_WINDUP &&
        distance2(s->pos,s->slam)<(SV_SLAM_RADIUS+30)*(SV_SLAM_RADIUS+30)) {
        SvPoint out=sv_sub(s->pos,s->slam);
        steer=sv_sq(out)>1?sv_unit(out):s->face;
        if (s->next_fan<54) danger=0;
    }
    steer=sv_unit(sv_add(steer,repel));
    in->stick_x=steer.x;
    in->stick_y=steer.y;
    in->pressed[ACT_A]=danger<31;
}
