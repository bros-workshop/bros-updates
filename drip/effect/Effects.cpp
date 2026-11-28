// drip effect library: dispatch, bounds, and the drop-in / alternative effects. The burn itself is untouched
// (effect/BurnEffect.cpp + effect/passes/*), it is only called from here.
#include "Effects.hpp"
#include "Pass.hpp"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>

namespace drip {

using burn::buildProgram;
using burn::drawRect;
using burn::quadVAO;
using burn::setCommonUniforms;

void effectBounds(Kind k, const FrameInput& in, float out[4]) {
    if (k == Kind::BURN) {
        burn::effectBounds(in, out);
        return;
    }
    float m[4];
    effectMargins(k, in.box[2], in.box[3], in.scale, m);
    float l = in.box[0] - m[0], t = in.box[1] - m[1], r = in.box[0] + in.box[2] + m[2], b = in.box[1] + in.box[3] + m[3];
    l = std::max(l, 0.f);
    t = std::max(t, 0.f);
    r = std::min(r, in.fbSize[0]);
    b = std::min(b, in.fbSize[1]);
    out[0] = l;
    out[1] = t;
    out[2] = r > l ? r - l : 0;
    out[3] = b > t ? b - t : 0;
}

// ------------------------------------------------------------------------------------------------ helpers

namespace {

// Uniforms of fx_common.glsl (on top of setCommonUniforms).
void setFxUniforms(GLuint prog, const FrameInput& in, int reverse, int fx, const float rect[4]) {
    GLint l;
    if ((l = glGetUniformLocation(prog, "uRadius")) >= 0) glUniform1f(l, in.radius);
    if ((l = glGetUniformLocation(prog, "uRoundPower")) >= 0) glUniform1f(l, in.roundPower);
    if ((l = glGetUniformLocation(prog, "uQuality")) >= 0) glUniform1f(l, in.quality);
    if ((l = glGetUniformLocation(prog, "uScanlines")) >= 0) glUniform1f(l, in.scanlines);
    if ((l = glGetUniformLocation(prog, "uMatte")) >= 0) glUniform1i(l, in.matte);
    if ((l = glGetUniformLocation(prog, "uReverse")) >= 0) glUniform1i(l, reverse);
    if ((l = glGetUniformLocation(prog, "uOutRect")) >= 0) glUniform4fv(l, 1, rect);
    if ((l = glGetUniformLocation(prog, "uFx")) >= 0) glUniform1i(l, fx);
    if ((l = glGetUniformLocation(prog, "uHasBack")) >= 0) glUniform1i(l, in.backTex ? 1 : 0);
    if ((l = glGetUniformLocation(prog, "uBackUV")) >= 0) glUniformMatrix3fv(l, 1, GL_FALSE, in.backUV);
    if ((l = glGetUniformLocation(prog, "uBack")) >= 0) {
        glUniform1i(l, 2);
        glActiveTexture(GL_TEXTURE2);
        glBindTexture(GL_TEXTURE_2D, in.backTex);
        glActiveTexture(GL_TEXTURE0);
    }
}

// Window-area factor in logical px (1.0 = the 1100x660 @1.5 test window), like the burn's particle density.
float densityOf(const FrameInput& in) {
    const float s = std::max(in.scale, 0.25f);
    return std::clamp((in.box[2] / s) * (in.box[3] / s) / 322667.f, 0.15f, 1.6f);
}

void scissorTo(const FrameInput& in, const float b[4]) {
    auto toWin = [&](float px, float py, float& wx, float& wy) {
        const float* m = in.projection;
        const float  cx = m[0] * px + m[3] * py + m[6];
        const float  cy = m[1] * px + m[4] * py + m[7];
        wx = (cx * 0.5f + 0.5f) * in.fbSize[0];
        wy = (cy * 0.5f + 0.5f) * in.fbSize[1];
    };
    float x0, y0, x1, y1;
    toWin(b[0], b[1], x0, y0);
    toWin(b[0] + b[2], b[1] + b[3], x1, y1);
    const float lx = std::min(x0, x1), ly = std::min(y0, y1), hx = std::max(x0, x1), hy = std::max(y0, y1);
    glEnable(GL_SCISSOR_TEST);
    glScissor((GLint)std::floor(lx), (GLint)std::floor(ly), (GLsizei)std::ceil(hx - lx + 1), (GLsizei)std::ceil(hy - ly + 1));
}

void outRectOf(Kind k, const FrameInput& in, float rect[4]) {
    if (in.outRect[2] > 0.f && in.outRect[3] > 0.f) {
        std::copy(in.outRect, in.outRect + 4, rect);
        return;
    }
    effectBounds(k, in, rect);
}

// The part of `rect` within `pad` fb px of the window box: surface passes only cover where they can draw
// (the caller cleared the rest of the canvas; for the blur matte that reads as "no blur" there).
void padBox(const FrameInput& in, float pad, const float rect[4], float out[4]) {
    const float l = std::max(rect[0], in.box[0] - pad), t = std::max(rect[1], in.box[1] - pad);
    const float r = std::min(rect[0] + rect[2], in.box[0] + in.box[2] + pad), b = std::min(rect[1] + rect[3], in.box[1] + in.box[3] + pad);
    out[0] = l;
    out[1] = t;
    out[2] = std::max(0.f, r - l);
    out[3] = std::max(0.f, b - t);
}

void drawInstances(GLuint prog, int count) {
    if (count <= 0) return;
    GLint l;
    if ((l = glGetUniformLocation(prog, "uCount")) >= 0) glUniform1i(l, count);
    glBindVertexArray(quadVAO());
    glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, count);
}

} // namespace

// ------------------------------------------------------------------------------------------------ stardust / scatter

class StardustFx {
  public:
    bool init(std::string& err) {
        m_surface = buildProgram("fx_quad.vert", "stardust_surface.frag", err);
        if (!m_surface) return false;
        m_stars = buildProgram("stardust_stars.vert", "fx_star.frag", err);
        return m_stars != 0;
    }
    void destroy() {
        if (m_surface) glDeleteProgram(m_surface);
        if (m_stars) glDeleteProgram(m_stars);
        m_surface = m_stars = 0;
    }
    void draw(Kind k, const FrameInput& in, bool particles) {
        const int reverse = k == Kind::SCATTER ? 1 : 0;
        float rect[4];
        outRectOf(k, in, rect);
        float srect[4];
        padBox(in, 28.f * in.scale, rect, srect);
        setCommonUniforms(m_surface, in);
        setFxUniforms(m_surface, in, reverse, 1, rect);
        drawRect(m_surface, srect);
        if (in.matte || !particles) return;
        const float density = densityOf(in);
        const int   n       = (int)((reverse ? 900.f : 650.f) * density * std::clamp(in.quality, 0.2f, 1.f));
        setCommonUniforms(m_stars, in);
        setFxUniforms(m_stars, in, reverse, 1, rect);
        GLint l;
        if ((l = glGetUniformLocation(m_stars, "uDensity")) >= 0) glUniform1f(l, density);
        drawInstances(m_stars, n);
    }

  private:
    GLuint m_surface = 0, m_stars = 0;
};

// ------------------------------------------------------------------------------------------------ portal

class PortalFx {
  public:
    bool init(std::string& err) {
        m_surface = buildProgram("fx_quad.vert", "portal_surface.frag", err);
        if (!m_surface) return false;
        m_sparks = buildProgram("portal_sparks.vert", "fx_star.frag", err);
        return m_sparks != 0;
    }
    void destroy() {
        if (m_surface) glDeleteProgram(m_surface);
        if (m_sparks) glDeleteProgram(m_sparks);
        m_surface = m_sparks = 0;
    }
    void draw(Kind k, const FrameInput& in, bool particles) {
        float rect[4];
        outRectOf(k, in, rect);
        float srect[4];
        padBox(in, 60.f * in.scale + 0.03f * std::min(in.box[2], in.box[3]), rect, srect);
        setCommonUniforms(m_surface, in);
        setFxUniforms(m_surface, in, 0, 2, rect);
        drawRect(m_surface, srect);
        if (in.matte || !particles) return;
        const float density = densityOf(in);
        const int   n       = (int)(1300.f * std::sqrt(density) * std::clamp(in.quality, 0.2f, 1.f));
        setCommonUniforms(m_sparks, in);
        setFxUniforms(m_sparks, in, 0, 2, rect);
        drawInstances(m_sparks, n);
    }

  private:
    GLuint m_surface = 0, m_sparks = 0;
};

// ------------------------------------------------------------------------------------------------ liquid

class LiquidFx {
  public:
    bool init(std::string& err) {
        m_surface = buildProgram("fx_quad.vert", "liquid_surface.frag", err);
        return m_surface != 0;
    }
    void destroy() {
        if (m_surface) glDeleteProgram(m_surface);
        m_surface = 0;
    }
    void draw(Kind k, const FrameInput& in) {
        float rect[4];
        outRectOf(k, in, rect);
        float srect[4];
        padBox(in, 20.f * in.scale, rect, srect);
        setCommonUniforms(m_surface, in);
        setFxUniforms(m_surface, in, 0, 3, rect);
        drawRect(m_surface, srect);
    }

  private:
    GLuint m_surface = 0;
};

// ------------------------------------------------------------------------------------------------ glitch / glitch-out

class GlitchFx {
  public:
    bool init(std::string& err) {
        m_surface = buildProgram("fx_quad.vert", "glitch_surface.frag", err);
        return m_surface != 0;
    }
    void destroy() {
        if (m_surface) glDeleteProgram(m_surface);
        m_surface = 0;
    }
    void draw(Kind k, const FrameInput& in) {
        float rect[4];
        outRectOf(k, in, rect);
        setCommonUniforms(m_surface, in);
        setFxUniforms(m_surface, in, k == Kind::GLITCH_OUT ? 1 : 0, 4, rect);
        drawRect(m_surface, rect);
    }

  private:
    GLuint m_surface = 0;
};

// ------------------------------------------------------------------------------------------------ library

EffectLibrary::EffectLibrary() :
    m_burn(new burn::BurnEffect), m_stardust(new StardustFx), m_portal(new PortalFx), m_liquid(new LiquidFx), m_glitch(new GlitchFx) {}

EffectLibrary::~EffectLibrary() {
    delete m_burn;
    delete m_stardust;
    delete m_portal;
    delete m_liquid;
    delete m_glitch;
}

bool EffectLibrary::init(std::string& err, std::string& warnings) {
    if (m_ready) return true;
    std::string e;
    if (!m_burn->init(e)) {
        err = "burn: " + e;
        return false;
    }
    if (!e.empty()) { // the burn reports disabled sub-passes here; a half fire looks broken
        m_burn->destroy();
        err = "burn: " + e;
        return false;
    }
    m_ok[(int)Kind::BURN] = true;
    auto one = [&](auto* fx, std::initializer_list<Kind> kinds, const char* name) {
        std::string fe;
        const bool  ok = fx->init(fe);
        if (!ok) {
            fx->destroy();
            while (!fe.empty() && (fe.back() == '\n' || fe.back() == ' ')) fe.pop_back();
            warnings += std::string(name) + " disabled: " + fe + "\n";
        }
        for (Kind k : kinds) m_ok[(int)k] = ok;
    };
    one(m_stardust, {Kind::STARDUST, Kind::SCATTER}, "stardust/scatter");
    one(m_portal, {Kind::PORTAL}, "portal");
    one(m_liquid, {Kind::LIQUID}, "liquid");
    one(m_glitch, {Kind::GLITCH, Kind::GLITCH_OUT}, "glitch");
    m_ready = true;
    return true;
}

void EffectLibrary::destroy() {
    if (!m_ready) return;
    m_stardust->destroy();
    m_portal->destroy();
    m_liquid->destroy();
    m_glitch->destroy();
    m_burn->destroy();  // last: it owns the shared quad VAO
    for (auto& ok : m_ok) ok = false;
    m_ready = false;
}

bool EffectLibrary::ready(Kind k) const {
    return m_ready && k != Kind::NONE && (int)k < kKinds && m_ok[(int)k];
}

bool EffectLibrary::prepareFire(int fire, std::string& err) {
    return m_ready && m_burn->prepareFire(fire, err);
}

void EffectLibrary::draw(Kind k, const FrameInput& in) {
    if (!ready(k) || in.box[2] <= 1 || in.box[3] <= 1) return;
    if (k == Kind::BURN) {
        m_burn->draw(in);
        return;
    }
    glEnable(GL_BLEND);
    glBlendEquation(GL_FUNC_ADD);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    glDisable(GL_DEPTH_TEST);
    glDisable(GL_CULL_FACE);
    float b[4];
    outRectOf(k, in, b);
    scissorTo(in, b);
    switch (k) {
        case Kind::STARDUST:
        case Kind::SCATTER: m_stardust->draw(k, in, benchParticles); break;
        case Kind::PORTAL: m_portal->draw(k, in, benchParticles); break;
        case Kind::LIQUID: m_liquid->draw(k, in); break;
        case Kind::GLITCH:
        case Kind::GLITCH_OUT: m_glitch->draw(k, in); break;
        default: break;
    }
    glDisable(GL_SCISSOR_TEST);
    glBindVertexArray(0);
}

} // namespace drip
