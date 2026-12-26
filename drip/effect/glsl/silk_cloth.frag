// silk_cloth.frag - shot silk: two dyes, one along each thread, so a fold turns from one color to the other. Folds
// change hue much more than brightness (EVEN), or they would flash as they sweep past.
in vec3 vN;
in vec3 vP;
in vec3 vT;
in vec2 vUv;
in vec2 vK;
uniform vec3  uDyeA, uDyeB, uLight;
uniform vec2  uSize;
uniform float uCalm;
uniform bool  uPicture;
uniform int   uMatte; // 1: this draw says how much of the desktop behind is blurred
out vec4 fragColor;

const float EVEN = 0.60;

vec3 filmic(vec3 x) { return clamp((x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14), 0.0, 1.0); }

void main() {
    vec4 w = uPicture ? windowColor(vUv) : vec4(0.0, 0.0, 0.0, 1.0);
    if (w.a < 0.004 || vK.y > 0.985) discard; // outside the window's corners, or through the point
    if (uMatte == 1) { // how much of what is behind it is frosted: the glass is there before it can be seen through
        fragColor = vec4(uPicture ? w.rrr : vec3(0.0), 1.0);
        return;
    }
    if (vK.x <= 0.0) { // not caught yet: the window, untouched
        fragColor = w;
        return;
    }
    vec3 n = normalize(vN);
    if (n.z < 0.0) n = -n;
    vec3  t = normalize(vT), l = normalize(uLight - vP), h = normalize(l + vec3(0.0, 0.0, 1.0));
    float lean = dot(n, t) * 1.3 + 0.35 * n.y;
    vec3  base = mix(uDyeA, uDyeB, smoothstep(-0.22, 0.42, lean));
    // Threads, only where they are big enough to see.
    vec2  threads = vUv * uSize * 1.9;
    float fine = 1.0 - smoothstep(0.7, 1.9, max(length(dFdx(threads)), length(dFdy(threads))));
    float weave = 0.95 + 0.07 * fine * sin(threads.x * 1.7) * sin(threads.y);
    float nh = max(0.0, dot(n, h)), along = dot(h, t), lit = max(0.0, dot(n, l));
    float sheen = pow(max(0.0, 1.0 - along * along), 30.0) * pow(nh, 4.0);
    vec3  silk = base * (0.06 + 0.70 * lit * lit) * weave
               + mix(base, vec3(1.0, 0.74, 0.56), 0.34) * (sheen * 0.17 * (0.3 + 0.7 * lit) + pow(nh, 42.0) * 0.42) * (1.0 - 0.6 * uCalm)
               + base * pow(1.0 - n.z, 3.0) * 0.5;
    // The window's picture stays woven in.
    vec3 print = pow(w.rgb / max(w.a, 0.01), vec3(2.2));
    if (uPicture) { // a bright page takes the dye; colored words on a dark one keep their own color
        float page = smoothstep(0.06, 0.70, dot(print, vec3(0.2126, 0.7152, 0.0722)));
        silk += print * print * mix(vec3(0.55), base * 1.15 + 0.035, page) * (1.0 - 0.55 * vK.y) * (0.3 + 0.7 * lit);
    }
    silk *= mix(1.0, 0.34, vK.y * (1.0 - n.z * 0.6)); // darker deep in the pinch
    silk = filmic(silk * 1.15);
    silk = max(vec3(0.0), mix(vec3(dot(silk, vec3(0.333))), silk, 1.12));
    float y = dot(silk, vec3(0.2126, 0.7152, 0.0722)) + 0.004;
    silk = min(silk * 0.125 * pow(y / 0.125, EVEN) / y, vec3(1.0));
    vec3  c = pow(mix(print, silk, vK.x), vec3(1.0 / 2.2));
    float a = mix(w.a, min(1.0, w.a * 6.0), smoothstep(0.0, 0.45, vK.x));
    c += (hash12(gl_FragCoord.xy) - 0.5) / 255.0;
    fragColor = vec4(max(c, 0.0) * a, a) * mix(1.0, uAlpha, vK.x); // windowColor() has uAlpha in it already
}
