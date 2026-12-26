// silk_cloth.vert - a sheet of simulated cloth as a smooth surface: a cubic spline through its knots, which arrive as
// a small float texture (x, y, z in logical px from the window's corner, and how far each one is gone).
uniform highp sampler2D uKnots;
uniform ivec4 uGrid;    // knots across, knots down, the first knot's column and row in the texture
uniform ivec2 uMesh;    // how finely the surface is drawn
uniform vec4  uRegion;  // the part of the screen being drawn (fb px)
uniform vec2  uMap;     // logical px -> fb px
uniform vec3  uEye;     // where it is seen from
uniform vec2  uSize;    // the window, logical px
uniform vec2  uFrom;    // where it was caught
uniform float uClock;   // seconds of cloth
uniform bool  uPicture; // this sheet is the window
out vec3 vN;
out vec3 vP;
out vec3 vT;
out vec2 vUv;
out vec2 vK; // 0 still a window, 1 silk; how far gone

void main() {
    vec2  uv = vec2(gl_VertexID >> 1, gl_InstanceID + (gl_VertexID & 1)) / vec2(uMesh);
    vec2  g = uv * vec2(uGrid.xy - 1);
    ivec2 c = min(ivec2(g), uGrid.xy - 2);
    vec2  f = g - vec2(c), h = 1.0 - f;
    vec2  w[4] = vec2[4](h * h * h / 6.0, (3.0 * f * f * f - 6.0 * f * f + 4.0) / 6.0, (3.0 * h * h * h - 6.0 * h * h + 4.0) / 6.0, f * f * f / 6.0);
    vec2  d[4] = vec2[4](-0.5 * h * h, f * (1.5 * f - 2.0), h * (2.0 - 1.5 * h), 0.5 * f * f);
    vec4  p = vec4(0.0);
    vec3  du = vec3(0.0), dv = vec3(0.0);
    ivec2 at = uGrid.zw + c - 1;
    for (int j = 0; j < 4; j++) {
        vec4 row = vec4(0.0);
        vec3 slope = vec3(0.0);
        for (int i = 0; i < 4; i++) {
            vec4 k = texelFetch(uKnots, at + ivec2(i, j), 0);
            row += k * w[i].x;
            slope += k.xyz * d[i].x;
        }
        p += row * w[j].y;
        du += slope * w[j].y;
        dv += row.xyz * d[j].y;
    }
    vec3 n = cross(du, dv);
    vN = n / max(length(n), 1e-5);
    vT = du / max(length(du), 1e-5);
    vP = p.xyz;
    vUv = uv;
    // The dye runs out from where it was caught.
    vK = vec2(uPicture ? smoothstep(0.0, 0.12, uClock - distance(uv * uSize, uFrom) / 13000.0) : 1.0, p.w);
    vec2 q = uEye.xy + (p.xy - uEye.xy) * uEye.z / (uEye.z - p.z);
    vec2 px = uBox.xy + q * uMap;
    gl_Position = vec4((px - uRegion.xy) / uRegion.zw * 2.0 - 1.0, -p.z / 600.0, 1.0);
}
