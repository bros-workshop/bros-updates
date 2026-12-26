// eclipse_edge.vert - a band along the moon's edge, only as wide as its light is long
uniform vec4 uMoon;
uniform vec4 uWay;
uniform vec4 uBand;  // from and to (radians from the way it goes), inside and outside the edge (fb px)
uniform int uSegments;
out vec2 vPx;
void main() {
    float a = mix(uBand.x, uBand.y, float(gl_VertexID >> 1) / float(uSegments));
    float half_ = 0.5 * (uBand.y - uBand.x) / float(uSegments);
    float r = (gl_VertexID & 1) == 0 ? uMoon.z - uBand.z : (uMoon.z + uBand.w) / cos(half_);
    vec2 u = uWay.xy, d = cos(a) * u + sin(a) * vec2(-u.y, u.x);
    vPx = uMoon.xy + d * r;
    gl_Position = vec4(pxToClip(vPx), 0.0, 1.0);
}
