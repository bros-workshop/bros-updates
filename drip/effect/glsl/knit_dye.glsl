// Yarn that is wound or drawn with is dyed by the liveliest things in a band of the page, not by one blank row.
// span: the part of the band that counts, across the page.
vec3 bandDye(float k, float bands, vec2 span, vec3 accent) {
    k = clamp(k, 0., bands - 1.);
    vec3 blank = straightPage(vec2(.985, (k + .5) / bands)), sum = blank * .02;
    float all = .02;
    for (int i = 0; i < 14; ++i) {
        vec3 c = straightPage(vec2(mix(span.x, span.y, (float(i) + .5) / 14.), (k + fract(float(i) * .618)) / bands));
        float chroma = max(c.r, max(c.g, c.b)) - min(c.r, min(c.g, c.b)), contrast = dot(c - blank, vec3(1.));
        float w = 5. * chroma * chroma + .22 * contrast * contrast;
        w = w * (.3 + 2. * w) + .001;
        sum += c * w;
        all += w;
    }
    // A dark band with nothing in it takes the page's strongest color, or the yarn would be lost against the night.
    vec3 c = sum / all;
    return mix(c, accent * .85, (1. - smoothstep(.05, .35, all)) * (1. - smoothstep(.12, .5, max(c.r, max(c.g, c.b)))));
}
