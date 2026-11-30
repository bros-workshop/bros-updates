#include "shell/render/programs/prism_glass_program.h"

#include "shell/render/prism_glass_node.h"

#include <algorithm>
#include <array>
#include <stdexcept>

namespace {

  constexpr char kVertexShaderSource[] = R"(
precision highp float;

attribute vec2 a_position;
uniform vec2 u_surface_size;
uniform vec2 u_quad_size;
uniform float u_bleed;
uniform mat3 u_transform;
varying vec2 v_card;

void main() {
    vec2 local = a_position * u_quad_size;
    vec3 pixel = u_transform * vec3(local, 1.0);
    v_card = local - vec2(u_bleed);
    vec2 n = pixel.xy / u_surface_size;
    gl_Position = vec4(n.x * 2.0 - 1.0, 1.0 - n.y * 2.0, 0.0, 1.0);
}
)";

  // Card-local logical px throughout (origin = card top-left). Light is additive (rgb may exceed alpha:
  // premultiplied "emissive"); alpha comes only from the glass body, the keyline and dissolve shards.
  constexpr char kFragmentShaderSource[] = R"(
precision highp float;

uniform float u_bleed;
uniform vec4 u_card;     // W, H, logicalScale, logical px per buffer px (aa)
uniform vec4 u_cuts;     // primary, secondary, opacity, 0
uniform vec4 u_well;     // x, y, w, h (w = 0: none)
uniform vec4 u_beds[4];  // text beds (w = 0: unused)
uniform vec4 u_smoke;    // rgb, bodyAlpha
uniform vec4 u_alpha;    // bedAlpha, keylineAlpha, rainbow, critical
uniform vec3 u_edge;
uniform vec3 u_accent;
uniform vec3 u_spec[8];
uniform float u_spec_n;
uniform vec4 u_f0;       // seed, seedRays, trace, heat
uniform vec4 u_f1;       // front, ripple, fan, wellFlash
uniform vec4 u_f2;       // rainbowFill, scan, restrike, restrikeE
uniform vec4 u_f3;       // fuse, dissolve, dissolveGlint, 0
varying vec2 v_card;

const float PI = 3.14159265;
const float SQ2 = 1.41421356;
const float ISQ2 = 0.70710678;

bool g_rainbow;

float hash(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}
vec3 hue(float h) {
    return clamp(abs(fract(h + vec3(0.0, 2.0 / 3.0, 1.0 / 3.0)) * 6.0 - 3.0) - 1.0, 0.0, 1.0);
}
vec3 specAt(float x) {
    float n = max(u_spec_n, 1.0);
    float xf = clamp(x, 0.0, 1.0) * (n - 1.0);
    vec3 c = u_spec[0];
    for (int i = 1; i < 8; i++) {
        if (float(i) < n) {
            c = mix(c, u_spec[i], clamp(xf - float(i - 1), 0.0, 1.0));
        }
    }
    return c;
}
// l in [-1, 1]: dispersed light. Angelic: physical spectrum (red outside, violet inside). Rainbow: deck stops.
vec3 disp(float l) {
    return g_rainbow ? specAt(l * 0.5 + 0.5) : hue(0.78 * (l * 0.5 + 0.5));
}
// Chamfered octagon SDF: primary cut at TL and BR, secondary at TR and BL. p relative to center.
float sdOct(vec2 p, vec2 b, float cp, float cs) {
    float d = max(abs(p.x) - b.x, abs(p.y) - b.y);
    float k = b.x + b.y;
    d = max(d, (-p.x - p.y - k + cp) * ISQ2);
    d = max(d, ( p.x + p.y - k + cp) * ISQ2);
    d = max(d, ( p.x - p.y - k + cs) * ISQ2);
    d = max(d, (-p.x + p.y - k + cs) * ISQ2);
    return d;
}
float sdBox(vec2 p, vec2 b) {
    vec2 q = abs(p) - b;
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0);
}
vec2 toCell(vec2 v) { return vec2(v.x - v.y, v.x + v.y) * (ISQ2 / 7.0); }
vec2 fromCell(vec2 c) { return vec2(c.x + c.y, c.y - c.x) * (ISQ2 * 7.0); }

void main() {
    float W = u_card.x, H = u_card.y, ls = u_card.z, aa = u_card.w;
    vec2 lp = v_card;
    vec2 b = vec2(W, H) * 0.5;
    vec2 p = lp - b;
    float cp = min(u_cuts.x, 0.30 * H);
    float cs = min(u_cuts.y, cp);
    float WH = W + H;
    bool crit = u_alpha.w > 0.5;
    g_rainbow = u_alpha.z > 0.5 && u_spec_n > 0.5 && !crit;
    vec3 white = vec3(1.0);

    float seed = u_f0.x, seedRays = u_f0.y, trace = u_f0.z, heat = u_f0.w;
    float front = u_f1.x, rippleA = u_f1.y, fan = u_f1.z, wellFlash = u_f1.w;
    float fill = u_f2.x, scanS = u_f2.y, restrike = u_f2.z, restrikeE = u_f2.w;
    float fuse = u_f3.x, fd = u_f3.y, glint = u_f3.z;
    bool dissolving = fd >= -0.5;
    float kprog = dissolving ? clamp(fd, 0.0, 1.0) : 0.0;

    // scanlines (Bouncer profile): pitch 3 logical px x logicalScale, gap rows keep 70 %
    float sl = 0.5 + 0.5 * cos(2.0 * PI * lp.y / (3.0 * ls));
    float scanLine = 0.70 + 0.30 * sl;

    // ---- outline: nearest segment, arc position (clockwise from V0), facing ----
    vec2 V[9];
    V[0] = vec2(-b.x + cp, -b.y); V[1] = vec2(b.x - cs, -b.y); V[2] = vec2(b.x, -b.y + cs);
    V[3] = vec2(b.x, b.y - cp);   V[4] = vec2(b.x - cp, b.y);  V[5] = vec2(-b.x + cs, b.y);
    V[6] = vec2(-b.x, b.y - cs);  V[7] = vec2(-b.x, -b.y + cp); V[8] = V[0];
    float d = sdOct(p, b, cp, cs);
    float best = 1e9, acc = 0.0, aNear = 0.0, si = 0.0;
    vec2 nrm = vec2(0.0, -1.0);
    for (int i = 0; i < 8; i++) {
        vec2 a = V[i];
        vec2 e = V[i + 1] - a;
        float l = max(length(e), 1e-4);
        vec2 tt = e / l;
        float s = clamp(dot(p - a, tt), 0.0, l);
        float dist = length(p - (a + tt * s));
        if (dist < best) { best = dist; aNear = acc + s; nrm = vec2(tt.y, -tt.x); si = float(i); }
        acc += l;
    }
    float Lp = acc, Lh = 0.5 * Lp;
    float cpL = cp * SQ2, csL = cs * SQ2;
    float topL = W - cp - cs, leftL = H - cp - cs;
    float acw = mod(aNear - (Lp - 0.5 * cpL) + Lp, Lp);      // clockwise arc from the seed (TL facet middle)
    float pathT = min(acw, Lp - acw) / Lh;                    // 0 seed .. 1 exit (BR facet middle)
    bool chamferSeg = mod(si, 2.0) > 0.5;
    float facing = dot(nrm, normalize(vec2(-1.0, -1.25)));
    vec2 seedP = (V[7] + V[0]) * 0.5;
    vec2 exitP = (V[3] + V[4]) * 0.5;

    // ---- formation and dissolution masks ----
    float q = (lp.x + lp.y) / WH;
    float db = (front - q) * WH;                              // px behind the crystallization front (> 0 = glass)
    float formed = front >= 1.06 ? 1.0 : smoothstep(-aa, aa, db);
    float cover = clamp(0.5 - d / aa, 0.0, 1.0);

    float popped = 0.0, shardInk = 0.0;
    vec3 shard = vec3(0.0);
    if (dissolving && d < 12.0) {
        vec2 id = floor(toCell(lp));
        float qc = (fromCell(id + 0.5).x + fromCell(id + 0.5).y) / WH + hash(id) * 0.07;
        popped = step(qc, fd);
        for (int j = -1; j <= 1; j++) {
            for (int i = -1; i <= 1; i++) {
                vec2 nid = id + vec2(float(i), float(j));
                vec2 ncc = fromCell(nid + 0.5);
                float nq = (ncc.x + ncc.y) / WH + hash(nid) * 0.07;
                float age = clamp((fd - nq) / 0.10, 0.0, 1.0);
                if (fd > nq && age < 1.0) {
                    float inside = step(sdOct(ncc - b, b, cp, cs), 0.0);
                    vec2 drift = vec2(5.0, -8.0) * age + (vec2(hash(nid + 3.1), hash(nid + 7.7)) - 0.5) * 6.0 * age;
                    vec2 rel = lp - ncc - drift;
                    float dd = abs(rel.x) + abs(rel.y) - 3.6 * (1.0 - age);
                    float m = clamp(0.5 - dd / aa, 0.0, 1.0) * inside;
                    shardInk = max(shardInk, clamp(1.5 - abs(dd + 0.2), 0.0, 1.0) * inside * 0.30 * (1.0 - age));
                    vec3 sc = crit ? u_edge : (g_rainbow ? specAt(hash(nid)) : mix(u_edge, disp(hash(nid) * 2.0 - 1.0), 0.35));
                    shard += m * mix(white, sc, 0.5) * pow(1.0 - age, 1.4) * 1.2;
                }
            }
        }
    }
    float dGate = dissolving ? smoothstep(-0.004, 0.004, q - fd) : 1.0;   // light still ahead of the dissolve front
    float alive = formed * (1.0 - popped);

    // ---- glass body ----
    float bed = 0.0;
    for (int i = 0; i < 4; i++) {
        vec4 r = u_beds[i];
        if (r.z > 0.0) {
            float sd = sdBox(lp - (r.xy + r.zw * 0.5), r.zw * 0.5);
            bed = max(bed, 1.0 - smoothstep(-7.0, 10.0, sd));   // soft, wide feather: a pool of shade, never a box
        }
    }
    float iconD = 1e4;
    if (u_well.z > 0.0) {
        float ws = min(u_well.z, u_well.w) / 44.0;
        iconD = sdOct(lp - (u_well.xy + u_well.zw * 0.5), u_well.zw * 0.5, 10.0 * ws, 3.0 * ws);
    }
    float iconIn = clamp(0.5 - iconD / aa, 0.0, 1.0);

    vec3 smoke = u_smoke.rgb * mix(1.12, 0.50, clamp(lp.y / H, 0.0, 1.0));
    smoke *= 1.0 - 0.35 * bed;
    smoke += vec3(0.035, 0.04, 0.05) * iconIn;
    // top facet sheen (y 1..3 px) and a faint diagonal upper facet catching the top-left light
    smoke += 0.05 * smoothstep(0.6, 1.2, lp.y) * (1.0 - smoothstep(2.6, 3.4, lp.y));
    float facetLine = (0.58 - 0.30 * lp.x / W) * H;
    smoke += 0.022 * (1.0 - smoothstep(facetLine - 0.8, facetLine + 0.8, lp.y)) * (1.0 - bed * 0.7);
    // bevel band: lit toward the top-left light, shaded away; the jewel facet catches the most
    float band = smoothstep(-5.0, -1.6, d) * (1.0 - smoothstep(-1.4, -0.4, d));
    smoke += band * (0.10 * max(facing, 0.0) * (chamferSeg ? 1.8 : 1.0)) - band * 0.06 * max(-facing, 0.0);

    // ripples: wake behind the front plus rings from the seed; both scale with the ripple envelope
    float rp = 0.0;
    if (rippleA > 0.001) {
        float dbp = max(db, 0.0);
        float wake = 0.30 * rippleA * exp(-dbp / 38.0) * smoothstep(0.0, 4.0, db) * sin(dbp * 2.0 * PI / 11.0);
        float r = length(p - seedP), R0 = max(front, 0.0) * WH * 0.62;
        float rings = 0.39 * rippleA * exp(-abs(r - R0) / 14.0) * sin((r - R0) * 0.36);
        rp = (wake + rings) * alive;
        smoke += vec3(0.30) * rp * max(rp, 0.0) - vec3(0.03) * max(-rp, 0.0);
    }
    smoke += (hash(floor(lp / aa)) - 0.5) * (2.4 / 255.0);

    float bodyA = u_smoke.a + u_alpha.x * bed + 0.10 * iconIn + 0.04 * rp;
    bodyA = clamp(max(bodyA, 0.55), 0.0, 1.0);
    float A = bodyA * cover * alive;
    vec3 rgb = max(smoke, 0.0) * A;
    float alpha = A;

    // dark keyline 1.1..2.6 px outside the silhouette (42 %): crisp on white pages, never blurred (< 0.5)
    float kl = smoothstep(0.5, 1.5, d) * (1.0 - smoothstep(2.1, 3.1, d));
    float keyGate = front >= 1.06 ? 1.0 : smoothstep(-2.0, 2.0, db + 6.0);
    float klA = u_alpha.y * kl * keyGate * dGate;
    rgb *= 1.0 - klA;
    alpha += klA * (1.0 - alpha);

    // ---- edge light ----
    vec3 add = vec3(0.0);
    vec3 base;
    if (crit) {
        base = u_edge;
    } else if (g_rainbow) {
        base = u_spec_n < 1.5 ? u_accent : specAt(pathT);   // single-color decks degrade to their accent
    } else {
        float cutHere = mod(si, 4.0) > 2.5 ? cp : cs;   // segments 3 (BR) and 7 (TL) are primary
        float res = chamferSeg ? 0.30 * clamp(cutHere / 16.0, 0.35, 1.0) : 0.0;
        base = mix(u_edge, disp(clamp(-d / 1.6, -1.0, 1.0)), res);
    }
    float core = exp(-(d / 0.75) * (d / 0.75));
    // Lead art pass: the angelic rest edge is light catching facets, not a stroke; keep its halo low.
    float ogK = (!crit && !g_rainbow) ? 0.20 : 0.50;
    // outer glow ends well inside the bleed so the node quad never shows as a box (white pages)
    float ogFall = 1.0 - smoothstep(7.0, 18.0, d);
    float og = d > 0.0 ? exp(-d / 7.0) * ogK * ogFall : 0.0;
    float ig = d < 0.0 ? exp(d / 5.0) * (crit ? 0.24 : 0.16) : 0.0;
    bool tracing = trace < 0.9999;
    float h = Lh * clamp(trace, 0.0, 1.0);
    float ds1 = h - acw, ds2 = h - (Lp - acw);
    float drawn = tracing ? max(smoothstep(-1.5, 1.5, ds1), smoothstep(-1.5, 1.5, ds2)) : 1.0;
    float behind = tracing ? max(max(ds1, 0.0) * step(0.0, ds1), max(ds2, 0.0) * step(0.0, ds2)) : 1e4;
    float hot = 1.0 + (heat - 1.0) * (tracing ? exp(-behind / 90.0) : 1.0);
    vec3 col = base;
    if (g_rainbow) {
        col = mix(white, base, clamp(fill + (tracing ? 0.85 * smoothstep(40.0, 260.0, behind) : 0.0), 0.0, 1.0));
    }
    float gather = dissolving ? exp(-abs(q - fd) * WH / 12.0) * (1.0 - kprog) * 1.6 : 0.0;
    float rimLo = (!crit && !g_rainbow) ? 0.30 : 0.58;   // angelic: shadowed edges fall off further
    float rim = mix(rimLo, 1.15, clamp(facing * 0.5 + 0.5, 0.0, 1.0)) * (chamferSeg ? 1.12 : 1.0);
    float lineW = drawn * dGate * hot * rim;
    add += (lineW + drawn * dGate * gather) * (core * mix(col, white, crit ? 0.22 : 0.55) + ig * col);   // critical reads red
    add += (lineW + drawn * dGate * gather * 0.25) * og * col * mix(1.0, scanLine, 0.60 * scanS);

    // ---- traveling heads (and the replacement restrike): white light dispersing at each chamfer ----
    bool headsOn = (tracing && trace > 0.0) || restrikeE > 0.001;
    if (headsOn && abs(d) < 40.0) {
        vec3 tap[7];
        vec3 mean = vec3(0.0);
        for (int i = 0; i < 7; i++) {
            tap[i] = disp(float(i) / 3.0 - 1.0);
            mean += tap[i];
        }
        mean = max(mean / 7.0, vec3(0.25)) * 7.0;
        float aTR = 0.5 * cpL + topL + 0.5 * csL;
        float aBL = 0.5 * cpL + leftL + 0.5 * csL;
        vec3 headL = vec3(0.0);
        for (int hh = 0; hh < 3; hh++) {
            float hp, ds, amp, corner;
            if (hh < 2) {
                if (!tracing || trace <= 0.0) continue;
                hp = h; ds = hh == 0 ? ds1 : ds2; corner = hh == 0 ? aTR : aBL;
                amp = smoothstep(0.0, 0.03, trace) * (1.0 - smoothstep(0.95, 1.0, trace));
            } else {
                if (restrikeE <= 0.001) continue;
                hp = clamp(restrike, 0.0, 1.0) * aTR; ds = hp - acw; corner = aTR;
                amp = 0.85 * restrikeE;
            }
            float spread = 0.55 * (cp * exp(-hp / 34.0) + cs * step(corner, hp) * exp(-(hp - corner) / 34.0)
                                   + cp * 0.8 * smoothstep(Lh - 30.0, Lh, hp));
            vec3 accH = vec3(0.0);
            for (int i = 0; i < 7; i++) {
                float x = ds - (float(i) / 3.0 - 1.0) * spread;
                float g = exp(-x * x / 98.0) + (x > 0.0 ? 0.30 * exp(-x / 55.0) : 0.0);
                accH += tap[i] * g;
            }
            accH /= mean;
            if (crit) accH = mix(accH, u_edge * dot(accH, vec3(0.333)) * 1.4, 0.6);
            headL += accH * amp;
        }
        float headProfile = core * 1.7 + og * 2.2 * mix(1.0, scanLine, 0.6 * scanS)
                          + (d < 0.0 ? exp(d / 14.0) * 0.45 : 0.0);
        add += headL * headProfile * dGate;
    }

    // ---- seed bloom on the TL facet: core, halo, rays along the facet (a four-point star) ----
    if (seed > 0.001) {
        float e = clamp(seed, 0.0, 1.0);
        vec2 r = p - seedP;
        float rr = length(r);
        float rad = 1.8 + 3.6 * e;
        float coreB = smoothstep(rad + 1.0, rad - 1.0, rr) * smoothstep(0.0, 0.25, e);
        float halo = exp(-rr / (5.0 + 17.0 * e)) * 0.85 * e;
        vec2 fdir = vec2(ISQ2, -ISQ2);
        float along = dot(r, fdir), across = dot(r, vec2(ISQ2, ISQ2));
        float rays = exp(-abs(across) / 0.9) * exp(-abs(along) / (10.0 + 34.0 * e)) * 0.9
                   + exp(-abs(along) / 0.9) * exp(-abs(across) / (6.0 + 16.0 * e)) * 0.40;
        rays *= crit ? 0.0 : seedRays * e;
        vec3 sc = mix(white, crit ? u_edge : vec3(0.85, 0.92, 1.0), 0.25);
        add += (coreB * 1.4 * e + halo + rays) * sc * mix(1.0, scanLine, 0.5 * scanS);
    }

    // ---- crystallization front: caustic line with a 1.8 px R/B fringe, nuclei glinting just ahead ----
    if (front > -0.04 && front < 1.06 && d < 0.5) {
        float amp = smoothstep(-0.04, 0.0, front) * (1.0 - smoothstep(0.90, 1.06, front)) * 0.65;
        if (dissolving) amp *= (1.0 - kprog) * smoothstep(0.0, 0.03, q - fd);
        vec3 fr = vec3(exp(-abs(db - 1.8) / 2.0), exp(-abs(db) / 2.0), exp(-abs(db + 1.8) / 2.0));
        if (g_rainbow) fr = mix(vec3(fr.g), fr.g * specAt(q) * 1.3, 0.6);
        add += fr * amp * cover * mix(1.0, scanLine, 0.4 * scanS);
        float nuc = step(0.988, hash(floor(lp / 2.0) + 17.0)) * exp(db / 5.0) * step(db, 0.0) * smoothstep(-14.0, -2.0, db);
        add += vec3(nuc) * amp * 1.4 * cover;
    }

    // ---- icon well facet edge (flashes as the front passes) ----
    if (u_well.z > 0.0) {
        float iedge = exp(-(iconD / 0.7) * (iconD / 0.7));
        vec3 ic = crit ? u_edge : u_accent;
        add += iedge * ic * (0.28 + 1.4 * wellFlash) * alive * dGate;
    }

    // ---- countdown fuse: hairline along the top edge from the TL facet ----
    if (fuse >= 0.0) {
        float x0 = cp, x1 = W - cs;
        float xe = mix(x0, x1, clamp(fuse, 0.0, 1.0));
        float yl = 3.1 * ls, lw = 0.55 * ls;   // one clear px inside the rim, scaled with the card
        float line = exp(-((lp.y - yl) / lw) * ((lp.y - yl) / lw))
                   * smoothstep(x0 - 0.5, x0 + 0.5, lp.x) * (1.0 - smoothstep(xe - 0.6, xe + 0.6, lp.x));
        float tip = exp(-length(lp - vec2(xe, yl)) / 1.6) * 0.5 * step(0.001, fuse);
        add += (line * 0.75 + tip) * (crit ? u_edge : u_accent) * alive;
    }

    // ---- exit fan: merged light leaves the BR facet, swung toward the card's bottom edge ----
    if (fan > 0.001 && !crit) {
        // Swung from the chamfer normal until it grazes along under the bottom edge: a 40 px fan then
        // drops at most ~24 px, so it stays inside the bleed.
        vec2 dir = normalize(vec2(-0.80, 0.60));
        vec2 r = p - exitP;
        float al = dot(r, dir), pe = dot(r, vec2(-dir.y, dir.x));
        if (al > 0.0) {
            float th = atan(pe, al) / 0.36;
            float m = exp(-al / 34.0) * smoothstep(0.0, 3.0, al) * exp(-th * th * 1.6) * (1.0 - smoothstep(28.0, 40.0, al));
            vec3 fc = mix(white, mix(disp(clamp(th * 0.9, -1.0, 1.0)), white, 0.12) * 1.3, smoothstep(2.0, 18.0, al));
            float landing = exp(-((al - 28.0) / 8.0) * ((al - 28.0) / 8.0)) * 0.30 * (1.0 - smoothstep(0.6, 1.1, abs(th)));
            add += (fc * (m + landing)) * fan * 1.6 * mix(1.0, scanLine, 0.5 * scanS) * smoothstep(0.0, 2.5, d);   // cast outside only
        }
        add += vec3(exp(-length(r) / 18.0) * 0.22 * fan);
    }

    // ---- last glint leaving the BR facet ----
    if (glint > 0.001) {
        float rr = length(p - exitP);
        add += (exp(-rr / 2.5) * 1.3 + exp(-rr / 14.0) * 0.4) * glint * (crit ? u_edge : mix(u_edge, white, 0.5));
    }

    rgb *= 1.0 - shardInk;
    alpha += shardInk * (1.0 - alpha);
    add += shard * mix(1.0, scanLine, 0.6 * scanS);

    // keep light inside the node quad: fade the last few px of the bleed
    float bl = u_bleed;
    float edgeDist = min(min(lp.x + bl, W + bl - lp.x), min(lp.y + bl, H + bl - lp.y));
    add *= smoothstep(0.0, 9.0, edgeDist);

    vec4 outc = vec4(rgb + add, alpha) * u_cuts.z;
    if (outc.a <= 0.0 && max(outc.r, max(outc.g, outc.b)) < 0.002) discard;
    gl_FragColor = outc;
}
)";

} // namespace

void PrismGlassProgram::ensureInitialized() {
  if (m_program.isValid()) {
    return;
  }

  m_program.create(kVertexShaderSource, kFragmentShaderSource);
  const GLuint id = m_program.id();
  m_position = glGetAttribLocation(id, "a_position");
  m_surfaceSize = glGetUniformLocation(id, "u_surface_size");
  m_quadSize = glGetUniformLocation(id, "u_quad_size");
  m_transform = glGetUniformLocation(id, "u_transform");
  m_bleed = glGetUniformLocation(id, "u_bleed");
  m_card = glGetUniformLocation(id, "u_card");
  m_cuts = glGetUniformLocation(id, "u_cuts");
  m_well = glGetUniformLocation(id, "u_well");
  m_beds = glGetUniformLocation(id, "u_beds");
  m_smoke = glGetUniformLocation(id, "u_smoke");
  m_alpha = glGetUniformLocation(id, "u_alpha");
  m_edge = glGetUniformLocation(id, "u_edge");
  m_accent = glGetUniformLocation(id, "u_accent");
  m_spec = glGetUniformLocation(id, "u_spec");
  m_specN = glGetUniformLocation(id, "u_spec_n");
  m_f0 = glGetUniformLocation(id, "u_f0");
  m_f1 = glGetUniformLocation(id, "u_f1");
  m_f2 = glGetUniformLocation(id, "u_f2");
  m_f3 = glGetUniformLocation(id, "u_f3");

  // Every uniform is live in the shader; a missing one means the program and this table drifted.
  if (m_position < 0 || m_surfaceSize < 0 || m_quadSize < 0 || m_transform < 0 || m_bleed < 0 || m_card < 0
      || m_cuts < 0 || m_well < 0 || m_beds < 0 || m_smoke < 0 || m_alpha < 0 || m_edge < 0 || m_accent < 0
      || m_spec < 0 || m_specN < 0 || m_f0 < 0 || m_f1 < 0 || m_f2 < 0 || m_f3 < 0) {
    throw std::runtime_error("failed to query prism glass shader locations");
  }
}

void PrismGlassProgram::resetLocations() noexcept {
  m_position = m_surfaceSize = m_quadSize = m_transform = m_bleed = -1;
  m_card = m_cuts = m_well = m_beds = m_smoke = m_alpha = m_edge = m_accent = -1;
  m_spec = m_specN = m_f0 = m_f1 = m_f2 = m_f3 = -1;
}

void PrismGlassProgram::destroy() {
  m_program.destroy();
  resetLocations();
}

void PrismGlassProgram::abandon() noexcept {
  m_program.abandon();
  resetLocations();
}

void PrismGlassProgram::draw(
    float surfaceWidth, float surfaceHeight, float width, float height, float pixelScale, float opacity,
    const PrismGlassStyle& style, const Mat3& transform
) const {
  if (!m_program.isValid() || width <= 0.0F || height <= 0.0F || style.cardW <= 0.0F || style.cardH <= 0.0F
      || opacity <= 0.0F) {
    return;
  }

  static constexpr std::array<GLfloat, 12> kVertices = {
      0.0F, 0.0F, 1.0F, 0.0F, 0.0F, 1.0F, 0.0F, 1.0F, 1.0F, 0.0F, 1.0F, 1.0F,
  };

  std::array<GLfloat, 16> beds{};
  for (std::size_t i = 0; i < style.beds.size(); ++i) {
    beds[i * 4 + 0] = style.beds[i].x;
    beds[i * 4 + 1] = style.beds[i].y;
    beds[i * 4 + 2] = style.beds[i].w;
    beds[i * 4 + 3] = style.beds[i].h;
  }
  const int specCount = std::clamp(style.spectrumCount, 0, 8);
  std::array<GLfloat, 24> spec{};
  for (std::size_t i = 0; i < 8; ++i) {
    // Pad unused stops with the last real one (or the edge) so the shader never reads garbage.
    const auto src = specCount > 0 ? std::min<std::size_t>(i, static_cast<std::size_t>(specCount - 1)) : 0;
    const Color& c = specCount > 0 ? style.spectrum[src] : style.edge;
    spec[i * 3 + 0] = c.r;
    spec[i * 3 + 1] = c.g;
    spec[i * 3 + 2] = c.b;
  }

  const float aa = 1.0F / std::max(pixelScale, 0.25F);

  glUseProgram(m_program.id());
  glUniform2f(m_surfaceSize, surfaceWidth, surfaceHeight);
  glUniform2f(m_quadSize, width, height);
  glUniformMatrix3fv(m_transform, 1, GL_FALSE, transform.m.data());
  glUniform1f(m_bleed, style.bleed);
  glUniform4f(m_card, style.cardW, style.cardH, std::max(style.logicalScale, 0.1F), aa);
  glUniform4f(m_cuts, style.cutPrimary, style.cutSecondary, std::clamp(opacity, 0.0F, 1.0F), 0.0F);
  glUniform4f(m_well, style.well.x, style.well.y, style.well.w, style.well.h);
  glUniform4fv(m_beds, 4, beds.data());
  glUniform4f(m_smoke, style.smoke.r, style.smoke.g, style.smoke.b, std::max(style.bodyAlpha, 0.55F));
  glUniform4f(
      m_alpha, std::max(style.bedAlpha, 0.0F), std::clamp(style.keylineAlpha, 0.0F, 0.49F), style.rainbow ? 1.0F : 0.0F,
      style.critical ? 1.0F : 0.0F
  );
  glUniform3f(m_edge, style.edge.r, style.edge.g, style.edge.b);
  glUniform3f(m_accent, style.accent.r, style.accent.g, style.accent.b);
  glUniform3fv(m_spec, 8, spec.data());
  glUniform1f(m_specN, static_cast<float>(specCount));
  glUniform4f(m_f0, style.seed, style.critical ? 0.0F : style.seedRays, style.trace, style.heat);
  glUniform4f(m_f1, style.front, style.ripple, style.critical ? 0.0F : style.fan, style.wellFlash);
  glUniform4f(m_f2, style.rainbowFill, style.scan, style.restrike, style.restrikeE);
  glUniform4f(m_f3, style.fuse, style.dissolve, style.dissolveGlint, 0.0F);

  const auto posAttr = static_cast<GLuint>(m_position);
  glVertexAttribPointer(posAttr, 2, GL_FLOAT, GL_FALSE, 0, kVertices.data());
  glEnableVertexAttribArray(posAttr);
  glDrawArrays(GL_TRIANGLES, 0, 6);
  glDisableVertexAttribArray(posAttr);
}
