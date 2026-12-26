// Two plies of wool twisted around each other, lit from the upper left.
// v: across the thread (-1..1 is about its width), turn: how far the twist has turned (radians), axis: direction on
// screen, page: straight page color, accent: the page's strongest color, soft: one pixel in units of v.
// Returns premultiplied color; w = coverage.
vec4 wool(vec3 page, vec3 accent, float v, float turn, vec2 axis, float soft, float lift) {
    float s = sin(turn), c = cos(turn);
    const float PLY = .58;
    float a = (v - .43 * s) / PLY, b = (v + .43 * s) / PLY;
    float za = .43 * c + PLY * sqrt(max(1. - a * a, 0.)), zb = -.43 * c + PLY * sqrt(max(1. - b * b, 0.));
    if (abs(a) >= 1.) za = -1.;
    if (abs(b) >= 1.) zb = -1.;
    bool first = za > zb;
    float d = first ? a : b, w = first ? 1. : -1.;
    float cover = sat((1. - min(abs(a), abs(b))) * PLY / soft + .5);
    d = clamp(d, -1., 1.);
    // The ply runs across the thread at a slant, so its round side turns with it.
    float slant = -.62 * w * c;
    vec2 across = vec2(-axis.y, axis.x);
    vec3 n = normalize(vec3(across * d + axis * slant * (.35 + .65 * abs(d)), .28 + sqrt(max(1. - d * d, 0.))));
    float diffuse = .5 + .5 * dot(n, LAMP);
    float crease = smoothstep(0., .34, abs(za - zb)); // where one ply dives under the other
    float strands = .5 + .5 * sin(8.5 * d + 2.6 * turn * w + 1.7 * sin(turn * .37));
    float fine = .5 + .5 * sin(19. * d - 3.9 * turn * w);
    float light = dot(page, vec3(.213, .715, .072));
    float shade = sat(.02 + .92 * diffuse * diffuse + .10 * strands + .06 * fine + .16 * lift) * mix(.52, 1., crease);
    // Light scatters inside wool: hollows go deeper in color, not gray.
    vec3 deep = page * page * .55 + page * .10 + accent * mix(.085, .02, light);
    vec3 body = mix(deep, page * 1.05 + .014, shade);
    const vec3 HALF = normalize(LAMP + vec3(0., 0., 1.));
    vec2 fiberDir = normalize(axis + across * slant * .8);
    float run = dot(fiberDir, HALF.xy);
    float sheen = pow(max(1. - run * run, 0.), 6.) * sqrt(max(1. - d * d, 0.)) * (.4 + .6 * strands);
    float glint = pow(max(dot(n, HALF), 0.), 16.) * (.5 + .5 * fine);
    vec3 silk = mix(mix(accent, vec3(1.), .4), vec3(1.), light);
    body += silk * mix(.22 * sheen + .30 * glint, .05 * sheen + .15 * glint, light);
    // Loose hairs stand off the thread and catch the light.
    float off = abs(v);
    float side = v > 0. ? 1. : -1.;
    float hair = sin(turn * 2.7 + side * 1.9 + 4.2 * off) * sin(turn * 1.31 - side * 3.1 * off + 1.7);
    float down = (.10 + .30 * sat(hair)) * sat((1.70 - off) / .75) * sat((1.70 - off) / .75) * step(.7, off);
    vec3 halo = mix(page, silk, .22) * (.75 + .35 * diffuse);
    float all = cover + down * (1. - cover);
    return vec4(min(body, 1.) * cover + min(halo, 1.) * down * (1. - cover), all);
}
