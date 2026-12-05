// shatter_light.frag - the Prism strike. Same vocabulary as the lock-screen Prism
// (bouncer/shaders/scene_prism.glsl: beam color, filament and glow widths, six split
// rays and their profile) and the Prism notification (angelic dispersion, white heads
// with cross rays, exit fan that turns from white to spectrum, exit glint).
// Output is premultiplied; colored light also tints, so it reads on white pages.
#include "fx_common.glsl"
uniform vec4 uStrike;    // impact (fb px), strike time in s (< 0: none), force 0..1
uniform vec4 uGlints[8]; // center (fb px), core size (fb px), strength
in vec2 vPx;
flat in int vKind;
out vec4 fragColor;

const vec3 beamColor = vec3(.81, .91, 1.);
vec3 hue(float h) { return clamp(abs(fract(h + vec3(0., 2. / 3., 1. / 3.)) * 6. - 3.) - 1., 0., 1.); }
// l in [-1, 1]: red outside, violet inside (Prism's angelic spectrum).
vec3 disp(float l) { return hue(.78 * (l * .5 + .5)); }

void main() {
    float s = uScale;
    vec3 add = vec3(0.);
    float tint = 0.;
    if (vKind == 0) {
        float t = uStrike.z;
        vec2 dir = normalize(vec2(1., .62));
        vec2 r = vPx - uStrike.xy;
        float al = dot(r, dir), pe = dot(r, vec2(-dir.y, dir.x));
        float reach = .62 * min(uFbSize.x, uFbSize.y);

        // The shaft lands in about 20 ms, holds while the cracks run, then goes.
        float landed = smoothstep(0., .022, t);
        float head = -reach * (1. - landed);
        float shaftOn = 1. - smoothstep(.055, .17, t);
        if (al < head && al > -reach) {
            float fall = exp(al / (.42 * reach)) * smoothstep(-reach, -.8 * reach, al);
            float lead = exp(-max(al - head + 1.5 * s, 0.) / (2. * s)) * (1. - landed) + landed;
            float scint = .72 + .28 * sin(al * .11 / s - t * 52.);
            float filament = exp(-pe * pe / (1.1 * s * s));
            float glow = exp(-pe * pe / (21. * s * s));
            float shaft = (1.36 * scint * filament + .20 * glow) * fall * lead * shaftOn;
            add += beamColor * shaft;
            // A keyline beside the filament and a cool veil under its glow keep the white
            // shaft legible on white pages, as Prism's keyline does on its cards.
            float key = exp(-pow((abs(pe) - 2.4 * s) / (.8 * s), 2.)) * fall * shaftOn * min(landed * 3., 1.);
            tint += .42 * key + .16 * glow * fall * shaftOn;
            add += vec3(.10, .16, .30) * .16 * glow * fall * shaftOn;
        }

        // Impact star: white head, cross rays, a halo; peaks just after the shaft lands.
        float hit = smoothstep(.014, .026, t) * exp(-max(t - .026, 0.) / .055);
        if (hit > .002) {
            float star = starShape(r, 2.6 * s, (22. + 40. * hit) * s);
            float halo = exp(-length(r) / (10. * s));
            add += mix(vec3(1.), beamColor, .25) * (1.5 * star + .45 * halo) * hit;
            // Dispersed ring around the head (red outside, violet inside) and a keyline under the spikes.
            float ring = length(r) - (7. + 16. * (1. - hit)) * s;
            float band = exp(-ring * ring / (14. * s * s));
            add += disp(clamp(-ring / (3.5 * s), -1., 1.)) * band * .85 * hit;
            tint += (.25 * halo + .45 * band + .35 * clamp(star - exp(-dot(r, r) / (6.8 * s * s)), 0., 1.)) * hit;
        }

        // Exit fan: six rays leave the impact, white where they merge, spectral beyond.
        float fanOn = smoothstep(.020, .046, t) * (1. - smoothstep(.11, .25, t));
        if (fanOn > .002) {
            float lengthNow = (.5 * length(uBox.zw) + 40. * s) * (.25 + .75 * smoothstep(.018, .09, t)) * (1. + .25 * uStrike.w);
            for (int k = 0; k < 6; k++) {
                float a = .04 + .075 * float(k);
                vec2 d = vec2(dir.x * cos(a) - dir.y * sin(a), dir.x * sin(a) + dir.y * cos(a));
                float along = dot(r, d), across = dot(r, vec2(-d.y, d.x));
                if (along <= 0.) continue;
                float width = (1.05 + .0065 * along / s) * s;
                float q = across / width;
                float profile = .19 * exp(-abs(q) * .38) + .73 * exp(-q * q);
                float extent = exp(-along / (.55 * lengthNow)) * (1. - smoothstep(lengthNow, lengthNow + 18. * s, along));
                float spectral = smoothstep(2. * s, 22. * s, along);
                vec3 dye = mix(disp(float(k) / 2.5 - 1.), beamColor, .09);
                float ray = profile * extent * fanOn;
                add += mix(vec3(1.), dye * 1.25, spectral) * ray * 1.05;
                tint += .55 * ray * spectral;
            }
        }
    } else {
        vec4 g = uGlints[vKind - 1];
        vec2 r = vPx - g.xy;
        float star = starShape(r, g.z, 7. * g.z);
        float ring = length(r) - 2.4 * g.z;
        vec3 fringe = disp(clamp(ring / (1.3 * g.z), -1., 1.)) * exp(-ring * ring / (2.2 * g.z * g.z));
        add += (mix(vec3(1.), beamColor, .25) * 1.3 * star + .32 * fringe) * g.w;
        tint += .18 * exp(-ring * ring / (2.2 * g.z * g.z)) * g.w;
    }
    tint = clamp(tint, 0., .7);
    if (max(max(add.r, add.g), max(add.b, tint)) < .002) discard;
    fragColor = vec4(add, tint);
}
