// The page's strongest color, from eight places on it, and how light the page is. Vertex shaders only.
vec3 straightPage(vec2 uv) {
    vec4 c = textureLod(uWindow, (uTexUV * vec3(uv, 1.)).xy, 0.);
    return c.rgb / max(c.a, .001) * smoothstep(0., .1, c.a);
}
vec3 pageAccent(out float lightness) {
    vec3 sum = vec3(0.), mean = vec3(0.);
    float weight = .0001;
    for (int i = 0; i < 8; ++i) {
        vec3 c = straightPage(vec2(.08 + .84 * fract(float(i) * .618 + .11), .05 + .9 * (float(i) + .5) / 8.));
        float hi = max(c.r, max(c.g, c.b)), chroma = hi - min(c.r, min(c.g, c.b));
        float w = chroma * chroma;
        sum += c / max(hi, .001) * w;
        weight += w;
        mean += c / 8.;
    }
    lightness = dot(mean, vec3(.333));
    return mix(vec3(lightness * .4 + .6), sum / weight, smoothstep(.0002, .012, weight));
}
