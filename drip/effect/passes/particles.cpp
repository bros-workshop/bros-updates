// ParticlesPass - owner: particles pass author. Instanced, stateless embers/sparks + glowing ash flakes.
//
// No per-frame buffers: every particle is a pure function of (instance index, seed, progress, time),
// computed in particles.vert. This file only decides how many particles a window gets and issues
// three instanced draws on the shared quad VAO:
//   1. far embers (even indices)      additive light, smaller/dimmer (depth cue)
//   2. ash flakes                     premultiplied, mostly opaque dark with a glowing rim
//   3. near embers (odd indices)      additive light, on top of the flakes
#include "../Pass.hpp"

#include <algorithm>

namespace burn {

bool ParticlesPass::init(std::string& err, int fire) {
    GLuint& prog = m_prog[fireIndex(fire)];
    if (!prog) prog = buildProgram("particles.vert", "particles.frag", err, fireDefines(fire));
    return prog != 0;
}

void ParticlesPass::destroy() {
    for (auto& p : m_prog) {
        if (p) glDeleteProgram(p);
        p = 0;
    }
}

void ParticlesPass::draw(const FrameInput& in) {
    const GLuint m_prog = this->m_prog[fireIndex(in.fire)];
    if (!m_prog || in.progress <= 0.f || in.progress >= 1.f) return;

    // Density follows the window's area in logical px (so 1x/1.5x/2x monitors get the same look),
    // normalized to the 1100x660 @1.5 test window; clamped so tiny windows still sparkle and huge
    // ones stay within budget.
    const float s = std::max(in.scale, 0.25f);
    const float logicalArea = (in.box[2] / s) * (in.box[3] / s);
    const float density = std::clamp(logicalArea / 322667.f, 0.12f, 1.6f);
    const int nEmbers = (int)(2600.f * density);
    const int nFlakes = (int)(560.f * density);

    setCommonUniforms(m_prog, in);
    const GLint uKind = glGetUniformLocation(m_prog, "uKind");
    const GLint uLayer = glGetUniformLocation(m_prog, "uLayer");
    const GLint uCount = glGetUniformLocation(m_prog, "uCount");
    glUniform1f(glGetUniformLocation(m_prog, "uDensity"), density);
    glBindVertexArray(quadVAO());

    // 1. far embers
    glUniform1i(uKind, 0);
    glUniform1i(uCount, nEmbers);
    glUniform1i(uLayer, 0);
    glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, (nEmbers + 1) / 2);
    // 2. ash flakes
    glUniform1i(uKind, 1);
    glUniform1i(uCount, nFlakes);
    glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, nFlakes);
    // 3. near embers
    glUniform1i(uKind, 0);
    glUniform1i(uCount, nEmbers);
    glUniform1i(uLayer, 1);
    glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, nEmbers / 2);
}

} // namespace burn
