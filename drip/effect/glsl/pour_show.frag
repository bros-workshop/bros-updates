// pour_show.frag - the finished folds over everything, blended so that light adds up without clipping.
uniform sampler2D uFolds;
uniform vec4 uTarget;
in vec2 vPx;
out vec4 fragColor;
void main() { fragColor = vec4(texture(uFolds, (vPx - uTarget.xy) / uTarget.zw).rgb, 0.0); }
