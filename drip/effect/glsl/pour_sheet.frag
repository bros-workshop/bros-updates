// pour_sheet.frag - one texel per corner of the grid: where its light lands (fb px), and how far that moves with
// its color, because water bends red and blue differently.
#include "pour_sheet.glsl"
layout(location = 0) out vec4 outLand;
layout(location = 1) out float outArrived;

void main() {
    vec2 px = pourPlace(gl_FragCoord.xy - 0.5), p = (px - uBox.xy) / uPour.z;
    outArrived = pourArrived(px);
    float loose = pourLoose(outArrived), pull = uFlow.z * loose * loose;
    const float e = 0.004;
    vec2 slope = vec2(pourHeight(p + vec2(e, 0.0)) - pourHeight(p - vec2(e, 0.0)), pourHeight(p + vec2(0.0, e)) - pourHeight(p - vec2(0.0, e))) / (2.0 * e);
    vec2 to = (uPour.xy - px) / uPour.z;
    float off = length(to);
    slope += uWay.x * 2.6 * cos(21.0 * off - 8.0 * uWater.z + 6.3 * fract(uWater.x)) * exp(-0.9 * off) * -to / max(off, 0.02) * smoothstep(0.0, 0.12, off);
    vec2 bend = slope * uPour.w * loose * mix(vec2(1.0), vec2(0.75, 1.5), uWay.y);
    bend.y += 0.10 * uWay.y * loose * loose;
    float turn = uFlow.w * loose * loose * exp(-0.6 * off * off), c = cos(turn), s = sin(turn);
    vec2 swirl = vec2(c * to.x + s * to.y, c * to.y - s * to.x) - to;
    vec2 land = p + bend * (1.0 - 0.55 * pull) + (to + 0.35 * swirl) * pull;
    outLand = vec4(uBox.xy + land * uPour.z, 0.09 * bend * uPour.z);
}
