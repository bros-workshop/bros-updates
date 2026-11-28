// SurfacePass - owner: surface pass author. Draws the window itself being consumed by the front.
#include "../Pass.hpp"

#include <algorithm>

namespace burn {

// Must match GONE_AT in surface.frag: by this progress nothing of the window remains.
static constexpr float kSurfaceGoneAt = 0.72f;
// The ignition flare spills a little outside the window box early on.
static constexpr float kFlareUntil = 0.14f;
static constexpr float kFlareMargin = 90.f;  // logical px

bool SurfacePass::init(std::string& err, int fire) {
    GLuint& prog = m_prog[fireIndex(fire)];
    if (!prog) prog = buildProgram("quad.vert", "surface.frag", err, fireDefines(fire));
    return prog != 0;
}

void SurfacePass::destroy() {
    for (auto& p : m_prog) {
        if (p) glDeleteProgram(p);
        p = 0;
    }
}

void SurfacePass::draw(const FrameInput& in) {
    if (in.progress >= kSurfaceGoneAt) return;  // window fully consumed: nothing left to draw
    float r[4] = {in.box[0], in.box[1], in.box[2], in.box[3]};
    if (in.progress < kFlareUntil) {
        float b[4];
        effectBounds(in, b);
        const float m = kFlareMargin * in.scale;
        float l = std::max(b[0], in.box[0] - m), t = std::max(b[1], in.box[1] - m);
        float rr = std::min(b[0] + b[2], in.box[0] + in.box[2] + m), bb = std::min(b[1] + b[3], in.box[1] + in.box[3] + m);
        r[0] = l;
        r[1] = t;
        r[2] = std::max(0.f, rr - l);
        r[3] = std::max(0.f, bb - t);
    }
    const GLuint prog = m_prog[fireIndex(in.fire)];
    if (!prog) return;
    setCommonUniforms(prog, in);
    drawRect(prog, r);
}

} // namespace burn
