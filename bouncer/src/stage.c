// stage.c - what each output shows behind the lock screen: the blurred wallpaper, a live background scene
// (the hero, on one output), ambient companion scenes on the others, or a frozen frame of one - and how
// fast. Decided from the options, the rig (tier, AC power, DisplayLink outputs), the Send level and the GL
// state; re-decided whenever one of them changes. Also feeds the scenes their inputs (pointer, kicks).
// SPDX-License-Identifier: MIT
#include "locker.h"

#include <json-c/json.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

// ------------------------------------------------------------------------------------------ the rig
void stage_load_rig(struct locker *L) {
    struct rig *r = &L->rig;
    memset(r, 0, sizeof *r);
    r->tier = 1;  // solid: the default look
    r->on_ac = true;
    char path[PATH_MAX];
    const char *e = getenv("HYPRBRO_RIG");
    if (e && e[0]) snprintf(path, sizeof path, "%s", e);
    else {
        const char *cfg = getenv("HYPRBRO_CONFIG");
        if (cfg && cfg[0]) snprintf(path, sizeof path, "%s/rig.json", cfg);
        else snprintf(path, sizeof path, "%s/.config/hyprbro/rig.json", getenv("HOME") ? getenv("HOME") : "");
    }
    size_t len;
    char *txt = read_file(path, 4 << 20, &len);
    json_object *root = txt ? json_tokener_parse(txt) : NULL;
    free(txt);
    if (root) {
        r->loaded = true;
        json_object *v;
        if (json_object_object_get_ex(root, "tier", &v) && json_object_is_type(v, json_type_string)) {
            const char *t = json_object_get_string(v);
            r->tier = !strcmp(t, "potato") ? 0 : !strcmp(t, "beast") ? 2 : 1;
        }
        json_object *now;
        if (json_object_object_get_ex(root, "now", &now) && json_object_object_get_ex(now, "on_ac", &v)) r->on_ac = json_object_get_boolean(v);
        const char *lists[2] = {"monitors", "remembered_monitors"};
        for (int k = 0; k < 2; k++) {
            json_object *arr;
            if (!json_object_object_get_ex(root, lists[k], &arr) || !json_object_is_type(arr, json_type_array)) continue;
            for (size_t i = 0; i < json_object_array_length(arr) && r->n_dl < RIG_MAX_DL; i++) {
                json_object *m = json_object_array_get_idx(arr, i), *dl, *con;
                if (json_object_object_get_ex(m, "displaylink", &dl) && json_object_get_boolean(dl) &&
                    json_object_object_get_ex(m, "connector", &con) && json_object_is_type(con, json_type_string))
                    snprintf(r->dl[r->n_dl++], sizeof r->dl[0], "%s", json_object_get_string(con));
            }
        }
        json_object_put(root);
    }
    // test / one-off overrides
    if ((e = getenv("BOUNCER_TIER"))) r->tier = !strcmp(e, "potato") ? 0 : !strcmp(e, "beast") ? 2 : 1;
    if ((e = getenv("BOUNCER_ON_AC"))) r->on_ac = atoi(e) != 0;
    if ((e = getenv("BOUNCER_TEST_DISPLAYLINK")) && r->n_dl < RIG_MAX_DL) snprintf(r->dl[r->n_dl++], sizeof r->dl[0], "%s", e);
    LOGD("rig: tier %s, %s, %d DisplayLink connector(s)%s", (const char *[]){"potato", "solid", "beast"}[r->tier], r->on_ac ? "on AC" : "on battery",
         r->n_dl, r->loaded ? "" : " (no rig.json: defaults)");
}

static bool is_displaylink(const struct locker *L, const struct output *o) {
    for (int i = 0; i < L->rig.n_dl; i++)
        if (!strcmp(L->rig.dl[i], o->name)) return true;
    return false;
}

// ------------------------------------------------------------------------------------------ the plan
static const struct output_cfg *ocfg(const struct locker *L, const struct output *o) {
    for (int i = 0; i < L->cfg.n_outs; i++)
        if (!strcmp(L->cfg.outs[i].name, o->name)) return &L->cfg.outs[i];
    return NULL;
}

bool stage_dark(const struct locker *L, const struct output *o) {
    if (L->hero_hint ? o == L->hero_hint : o->main) return false;
    const struct output_cfg *cfg = ocfg(L, o);
    if (cfg && cfg->amb != AMB_AUTO) return cfg->amb == AMB_OFF;
    return L->cfg.amb == AMB_OFF && (!cfg || cfg->bg != BG_SCENE);
}

// Scenes allowed at all? (GPU path, not bailed/safe/locked-in)
static bool scenes_allowed(const struct locker *L) {
    const struct config *c = &L->cfg;
    return L->use_gl && c->style != STYLE_PLAIN && c->send != SEND_LOCKED_IN && !c->bailed && !c->safe && !L->scenes_broken;
}

// quality 0..2, 3 = one frozen frame; *fps = pacing for a live one
static int pick_quality(const struct locker *L, const struct output *o, const struct scene_def *d, bool ambient, float *fps) {
    const struct config *c = &L->cfg;
    bool dl = is_displaylink(L, o);
    int q;
    if (c->bg_quality >= 0) q = c->bg_quality;
    else {
        q = L->rig.tier == 2 ? 2 : L->rig.tier == 1 ? 1 : 3;
        if (!L->rig.on_ac) q = 3;                           // on battery: one still frame (no frames after it)
        if (ambient && q == 2 && L->rig.tier < 2) q = 1;
    }
    if (c->less_motion && (!strcmp(d->name, "prism") || !strcmp(d->name, "nightmarket"))) q = 3;
    if (c->send == SEND_CHILL) q = 3;                       // chill: a still frame and the cheap shimmer
    if (dl && L->rig.tier == 0) q = 3;                      // unpaced output on a weak rig
    float f = (float)(d->fps < c->bg_fps ? d->fps : c->bg_fps);
    if (dl && f > 12) f = 12;                               // evdi has no vblank pacing: time-paced, lower
    if (dl && q < 3 && q > 0) q = 0;
    *fps = f;
    return q;
}

static void assign(struct locker *L, struct output *o, const struct scene_def *d, int q, float fps, bool ambient) {
    struct scene_rt *rt = &o->scn;
    bool frozen = q >= 3;
    int qq = frozen ? (L->rig.tier == 2 ? 2 : 1) : q;       // a frozen frame can afford a good one
    if (rt->def == d && rt->quality == qq && rt->ambient == ambient && rt->frozen == frozen) {
        rt->fps = fps;
        return;
    }
    if (L->use_gl && L->gl) scene_release(rt);
    double intro = rt->intro_t0;
    memset(rt, 0, sizeof *rt);
    rt->def = d;
    rt->quality = qq;
    rt->ambient = ambient;
    rt->frozen = frozen;
    rt->fps = fps;
    rt->intro_t0 = intro;
    o->dirty = true;
    if (d) LOGD("stage %s: %s%s, quality %d, %s", o->name, d->name, ambient ? " (ambient)" : "", qq, frozen ? "frozen frame" : "live");
}

void stage_plan(struct locker *L) {
    struct config *c = &L->cfg;
    struct output *hero = NULL, *o;
    wl_list_for_each(o, &L->outputs, link) if (o->main && (!hero || o == L->hero_hint)) hero = o;
    const struct scene_def *hero_def = NULL;
    wl_list_for_each(o, &L->outputs, link) {
        bool is_hero = o == hero;
        const struct output_cfg *oc = ocfg(L, o);
        const struct scene_def *d = NULL;
        bool ambient = !is_hero;
        if (!scenes_allowed(L) || (!is_hero && L->cfg.others == OTHERS_BLANK)) {
            assign(L, o, NULL, 0, 0, false);
            continue;
        }
        if (is_hero) {
            enum bgkind k = oc && oc->bg != BG_AUTO ? oc->bg : c->bg;
            const char *name = oc && oc->bg == BG_SCENE ? oc->scene : c->bg_scene;
            if (k == BG_SCENE) d = scene_find(name);
            else if (k == BG_AUTO && L->rig.tier >= 1) d = scene_find(L->auto_scene);
            hero_def = d;
        }
        float fps = 0;
        int q = 0;
        if (is_hero) {
            if (d) q = pick_quality(L, o, d, false, &fps);
        } else {
            // the other outputs: [outputs.X] ambient/background, else the global ambient choice
            enum ambkind ak = oc && oc->amb != AMB_AUTO ? oc->amb : c->amb;
            const char *aname = oc && oc->amb == AMB_SCENE ? oc->amb_scene : c->amb_scene;
            if (oc && oc->amb == AMB_AUTO && oc->bg == BG_SCENE) ak = AMB_SCENE, aname = oc->scene;
            // the hero decides "auto" and "mirror"; it is planned first only if it comes first, so look it up
            if (!hero_def && hero) {
                const struct output_cfg *hc = ocfg(L, hero);
                enum bgkind hk = hc && hc->bg != BG_AUTO ? hc->bg : c->bg;
                if (hk == BG_SCENE) hero_def = scene_find(hc && hc->bg == BG_SCENE ? hc->scene : c->bg_scene);
                else if (hk == BG_AUTO && L->rig.tier >= 1) hero_def = scene_find(L->auto_scene);
            }
            if (ak == AMB_SCENE) d = scene_find(aname);
            else if (ak == AMB_AUTO && hero_def) d = scene_find(hero_def->pairs[0] ? hero_def->pairs : "shadows");
            else if ((ak == AMB_MIRROR || ak == AMB_STATIC) && hero_def) d = hero_def;
            if (d) {
                q = pick_quality(L, o, d, true, &fps);
                if (ak == AMB_MIRROR && q < 3) q = 0;
                if (ak == AMB_STATIC) q = 3;
                // companions are slow by nature: 20 fps on a beast, 15 elsewhere (DisplayLink: 12, above)
                float cap = L->rig.tier == 2 ? 20.f : 15.f;
                if (fps > cap) fps = cap;
            }
        }
        if (d && !strcmp(d->kind, "test") && !getenv("BOUNCER_TEST_ALLOW")) d = NULL;
        assign(L, o, d, q, fps, ambient);
    }
}

// ------------------------------------------------------------------------------------------ inputs
void stage_pointer(struct locker *L, struct output *o, double x, double y) {
    if (!o || o->lw <= 0 || o->lh <= 0) return;
    L->ptr_target[0] = (float)(x / o->lw * 2.0 - 1.0);
    L->ptr_target[1] = (float)(1.0 - y / o->lh * 2.0);
    L->ptr_moved = now_s();
}
void stage_kick(struct locker *L, float energy, float alarm) {
    double now = now_s();
    struct scene_inputs *in = &L->scene_in;
    if (energy > 0) {
        float cur = in->energy * (float)exp(-(now - L->energy_t) / 0.8);
        in->energy = fminf(1.f, cur + energy);
        L->energy_t = now;
    }
    if (alarm > 0) {
        in->alarm = fminf(1.f, alarm);
        L->alarm_t = now;
    }
    L->post_kick = fmaxf(L->post_kick * (float)exp(-(now - L->post_kick_t) / 0.25), alarm > 0 ? 1.f : energy);
    L->post_kick_t = now;
}

// inputs as of `now` (smoothed pointer, trail ages, decayed kicks) - called once per scene frame
void stage_inputs(struct locker *L, double now, struct scene_inputs *out) {
    struct scene_inputs *in = &L->scene_in;
    float dt = L->inputs_t > 0 ? (float)fmin(now - L->inputs_t, 0.25) : 0.f;
    L->inputs_t = now;
    float k = dt > 0 ? 1.f - expf(-dt / 0.35f) : 1.f;
    float px = in->pointer[0], py = in->pointer[1];
    in->pointer[0] += (L->ptr_target[0] - in->pointer[0]) * k;
    in->pointer[1] += (L->ptr_target[1] - in->pointer[1]) * k;
    if (dt > 0) {
        float kv = 1.f - expf(-dt / 0.2f);
        in->pointer_v[0] += ((in->pointer[0] - px) / dt - in->pointer_v[0]) * kv;
        in->pointer_v[1] += ((in->pointer[1] - py) / dt - in->pointer_v[1]) * kv;
    }
    // trail: a sample every 66 ms while the pointer moves
    if (L->ptr_moved > 0 && now - L->trail_last >= 0.066 && now - L->ptr_moved < 0.2) {
        memmove(&L->trail_t[1], &L->trail_t[0], sizeof L->trail_t[0] * (SCENE_TRAIL - 1));
        memmove(&L->trail_xy[1], &L->trail_xy[0], sizeof L->trail_xy[0] * (SCENE_TRAIL - 1));
        L->trail_t[0] = now;
        L->trail_xy[0][0] = L->ptr_target[0];
        L->trail_xy[0][1] = L->ptr_target[1];
        L->trail_last = now;
    }
    *out = *in;
    for (int i = 0; i < SCENE_TRAIL; i++) {
        if (L->trail_t[i] <= 0) {
            out->trail[i][2] = -1.f;
            continue;
        }
        out->trail[i][0] = L->trail_xy[i][0];
        out->trail[i][1] = L->trail_xy[i][1];
        out->trail[i][2] = (float)(now - L->trail_t[i]);
        float sp = 0;
        if (i + 1 < SCENE_TRAIL && L->trail_t[i + 1] > 0) {
            double dtt = L->trail_t[i] - L->trail_t[i + 1];
            if (dtt > 0) sp = (float)(hypot(L->trail_xy[i][0] - L->trail_xy[i + 1][0], L->trail_xy[i][1] - L->trail_xy[i + 1][1]) / dtt);
        }
        out->trail[i][3] = sp;
    }
    out->energy = in->energy * (float)exp(-(now - L->energy_t) / 0.8);
    out->alarm = in->alarm * (float)exp(-(now - L->alarm_t) / 0.6);
}

// ------------------------------------------------------------------------------------------ pacing
// Is a new frame of o's live scene due? *wait = seconds until it is (when not).
bool stage_due(struct locker *L, struct output *o, double now, double *wait) {
    struct scene_rt *rt = &o->scn;
    if (!rt->def || rt->failed || o->power_off) return false;
    if (rt->frozen) return !rt->have_frame;
    float fps = rt->fps > 0 ? rt->fps : 30;
    double iv = 1.0 / fps;
    double since = now - rt->last;
    if (!rt->have_frame || since >= iv - 0.003) return true;
    *wait = iv - since;
    return false;
}

// Before drawing o: bring its scene's frame up to date (scene_alpha = how visible the scene is).
void stage_render(struct locker *L, struct output *o, double now, float scene_alpha) {
    struct scene_rt *rt = &o->scn;
    if (!rt->def || rt->failed || !L->use_gl) return;
    if (scene_alpha <= 0.001f && !rt->frozen) return;  // still behind the switch-off: nothing to show yet
    if (rt->intro_t0 <= 0 && !rt->frozen) rt->intro_t0 = now;
    double w;
    if (!stage_due(L, o, now, &w)) return;
    struct scene_inputs in;
    stage_inputs(L, now, &in);
    in.seed = L->scene_seed;
    double t = now;
    if (rt->frozen) {                                     // a settled moment of the scene
        rt->t0 = now - 7.0;
        rt->intro_t0 = 0;
        memset(&in, 0, sizeof in);
        for (int i = 0; i < SCENE_TRAIL; i++) in.trail[i][2] = -1;
        in.seed = L->scene_seed;
    }
    if (rt->frozen && rt->def->feedback) {  // a frozen frame of a fluid needs its history: 5 s of steps
        for (int i = 0; i < 150 && !rt->failed; i++) scene_render(rt, o->pw, o->ph, t - 5.0 + i / 30.0, &in, &L->cfg);
    }
    if (!scene_render(rt, o->pw, o->ph, t, &in, &L->cfg)) {
        LOGW("scene %s failed on %s: showing the wallpaper", rt->def->name, o->name);
        L->scenes_broken = true;  // one broken scene: no more scene attempts this lock (fail plain, still locked)
        stage_plan(L);
    }
}
