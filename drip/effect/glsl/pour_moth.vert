// pour_moth.vert - small moths made of the same light. Opening, one carries the last fold to the far corner; closing,
// the window can come apart into a few of them, and they all fly back to where the light belongs.
layout(location = 0) in vec2 aCorner;
uniform vec2 uFrom, uTo;   // fb px
uniform vec2 uWhen;        // when the first is there and when the last has landed
uniform float uSize, uSwarm;
out vec2 vWing;            // across the wings and along the body, about -1..1
flat out vec3 vLife;       // how wide the wings are open, how bright, whose

void main() {
    vec3 a = hash31(float(gl_InstanceID) * 7.31 + uSeed * 97.0 + 0.7), b = hash31(float(gl_InstanceID) * 3.17 + uSeed * 41.0 + 5.1);
    float start = mix(uWhen.x, uWhen.x + 0.20 * a.x, uSwarm), t = clamp((uProgress - start) / (uWhen.y - 0.10 * b.x * uSwarm - start), 0.0, 1.0);
    vec2 from = mix(uFrom, uBox.xy + uBox.zw * (0.12 + 0.76 * vec2(a.y, a.z)), uSwarm), way = uTo - from;
    float far = length(way), ease = t * t * (3.0 - 2.0 * t);
    vec2 side = vec2(way.y, -way.x) / max(far, 1.0) * (way.x < 0.0 ? -1.0 : 1.0);
    float bow = (0.24 + 0.22 * b.y) * mix(1.0, 2.0 * b.z - 1.0, uSwarm);
    // A moth never flies straight: it drops with each closed wing and jumps with the next beat.
    float beat = 9.0 * 6.2831853 * t + 6.0 * b.x, jump = sin(beat) * 0.014 + sin(23.0 * t + 6.0 * a.z) * 0.030 * (1.0 - t);
    vec2 at = from + way * ease + side * far * bow * 4.0 * ease * (1.0 - ease) + vec2(0.4 * jump, -jump) * min(uBox.z, uBox.w);
    float after = min(ease + 0.03, 1.0), turn = 1.0 - 2.0 * after;
    vec2 head = way + side * far * bow * 4.0 * turn + vec2(0.0, -0.35 * far * (1.0 - t));
    head /= max(length(head), 1.0);
    float size = uSize * mix(1.0, 0.45 + 0.65 * a.y, uSwarm) * mix(1.0, 0.45, uSwarm * smoothstep(0.7, 1.0, t));
    vWing = (aCorner * 2.0 - 1.0) * vec2(1.12, 1.18);
    vLife = vec3(0.22 + 0.78 * abs(cos(0.5 * beat)), smoothstep(0.0, 0.10, t) * (1.0 - smoothstep(0.90, 1.0, t)), a.y);
    gl_Position = vec4(pxToClip(at + size * (vWing.x * vLife.x * vec2(-head.y, head.x) - vWing.y * -head)), 0.0, 1.0);
}
