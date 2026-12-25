// drip effect library: dispatch, bounds, and the drop-in / alternative effects. The burn itself is untouched
// (effect/BurnEffect.cpp + effect/passes/*), it is only called from here.
#include "Effects.hpp"
#include "Pass.hpp"
#include "PebbleMesh.hpp"
#include "ShatterMesh.hpp"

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
    if (k == Kind::SLIME || (k == Kind::SHATTER && in.force > .05f && !in.shatterReducedMotion)) {
        out[0] = out[1] = 0.f;
        out[2] = in.fbSize[0];
        out[3] = in.fbSize[1];
        return;
    }
    float m[4];
    if (k == Kind::SHATTER && in.shatterReducedMotion)
        std::fill_n(m, 4, 0.f);
    else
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
    m_grains(new PebbleMesh), m_burn(new burn::BurnEffect), m_stardust(new StardustFx), m_portal(new PortalFx), m_liquid(new LiquidFx), m_glitch(new GlitchFx), m_shards(new ShatterMesh) {}

EffectLibrary::~EffectLibrary() {
    delete m_grains;
    delete m_shards;
    delete m_burn;
    delete m_stardust;
    delete m_portal;
    delete m_liquid;
    delete m_glitch;
}

void EffectLibrary::prebuild(const std::function<bool()>& stop) {
    // What init() asks for. A pair missing here is only built later, by init().
    static constexpr const char* programs[][2] = {
        {"quad.vert", "surface.frag"},           {"flames_grid.vert.glsl", "flames_back.frag"}, {"flames_grid.vert.glsl", "flames_front.frag"},
        {"particles.vert", "particles.frag"},    {"fx_quad.vert", "stardust_surface.frag"},     {"stardust_stars.vert", "fx_star.frag"},
        {"fx_quad.vert", "portal_surface.frag"}, {"portal_sparks.vert", "fx_star.frag"},        {"fx_quad.vert", "liquid_surface.frag"},
        {"fx_quad.vert", "glitch_surface.frag"}, {"fx_quad.vert", "crossfade.frag"},            {"spiral.vert", "spiral.frag"},
        {"smoke.vert", "smoke.frag"},            {"shatter.vert", "shatter.frag"},              {"shatter_light.vert", "shatter_light.frag"},
        {"slime.vert", "slime.frag"},
    };
    while (!stop()) {
        const size_t next = burn::stockNext++;
        if (next >= std::size(programs)) return;
        burn::stockProgram(programs[next][0], programs[next][1]);
    }
}

bool EffectLibrary::init(std::string& err, std::string& warnings, bool burnOnly) {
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
    if (burnOnly) {
        m_ready = true;
        return true;
    }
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
    m_fade = buildProgram("fx_quad.vert", "crossfade.frag", e);
    m_spiral = buildProgram("spiral.vert", "spiral.frag", e);
    m_ok[(int)Kind::SPIRAL] = m_spiral && m_fade;
    if (m_ok[(int)Kind::SPIRAL]) m_grains->init();
    else warnings += "spiral disabled: " + e + "\n";
    m_smoke = buildProgram("smoke.vert", "smoke.frag", e);
    m_ok[(int)Kind::SMOKE] = m_smoke != 0;
    if (!m_smoke) warnings += "smoke disabled: " + e + "\n";
    m_shatter = buildProgram("shatter.vert", "shatter.frag", e);
    m_ok[(int)Kind::SHATTER] = m_shatter != 0;
    if (m_shatter) {
        m_shards->init();
        if (!m_shards->lightError.empty()) warnings += "shatter light disabled: " + m_shards->lightError + "\n";
    } else warnings += "shatter disabled: " + e + "\n";
    m_slime = buildProgram("slime.vert", "slime.frag", e);
    m_ok[(int)Kind::SLIME] = m_slime != 0;
    if (!m_slime) warnings += "slime disabled: " + e + "\n";
    m_ready = true;
    return true;
}

void EffectLibrary::destroy() {
    if (!m_ready) return;
    m_grains->destroy();
    m_shards->destroy();
    glDeleteProgram(m_shatter);
    m_shatter = 0;
    glDeleteProgram(m_fade);
    glDeleteProgram(m_spiral);
    glDeleteProgram(m_smoke);
    glDeleteProgram(m_slime);
    glDeleteFramebuffers(1, &m_slimeBackdropFbo);
    glDeleteTextures(1, &m_slimeBackdrop);
    m_slimeBackdropFbo = m_slimeBackdrop = 0;
    m_slimeBackdropSize[0] = m_slimeBackdropSize[1] = 0;
    m_fade = m_spiral = m_smoke = 0;
    m_stardust->destroy();
    m_portal->destroy();
    m_liquid->destroy();
    m_glitch->destroy();
    m_burn->destroy();  // last: it owns the shared quad VAO
    for (auto& ok : m_ok) ok = false;
    m_ready = false;
}

bool EffectLibrary::ready(Kind k, bool shatterReducedMotion) const {
    if (k == Kind::SHATTER && shatterReducedMotion)
        return m_ready && m_fade;
    return m_ready && k != Kind::NONE && (int)k < kKinds && m_ok[(int)k];
}

bool EffectLibrary::prepareFire(int fire, std::string& err) {
    return m_ready && m_burn->prepareFire(fire, err);
}

void EffectLibrary::captureSlimeBackdrop(FrameInput& in) {
    GLint samples;
    glGetIntegerv(GL_SAMPLES, &samples);
    if (samples != 0) return;

    // The draw target cannot also be sampled by a shader drawing into it.
    // A half-resolution copy is enough for the small, curved lenses.
    GLint draw, read;
    glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &draw);
    glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &read);
    glBindFramebuffer(GL_READ_FRAMEBUFFER, GLuint(draw));
    GLint source;
    glGetIntegerv(GL_READ_BUFFER, &source);
    if (source == GL_NONE || glCheckFramebufferStatus(GL_READ_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE) {
        glBindFramebuffer(GL_READ_FRAMEBUFFER, GLuint(read));
        return;
    }

    const int width = std::max(1, int(in.fbSize[0]) / 2);
    const int height = std::max(1, int(in.fbSize[1]) / 2);
    if (!m_slimeBackdropFbo) glGenFramebuffers(1, &m_slimeBackdropFbo);
    glBindFramebuffer(GL_DRAW_FRAMEBUFFER, m_slimeBackdropFbo);
    if (width != m_slimeBackdropSize[0] || height != m_slimeBackdropSize[1]) {
        glDeleteTextures(1, &m_slimeBackdrop);
        glGenTextures(1, &m_slimeBackdrop);
        glActiveTexture(GL_TEXTURE2);
        glBindTexture(GL_TEXTURE_2D, m_slimeBackdrop);
        glTexStorage2D(GL_TEXTURE_2D, 1, GL_RGBA8, width, height);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
        glFramebufferTexture2D(GL_DRAW_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, m_slimeBackdrop, 0);
        glActiveTexture(GL_TEXTURE0);
        m_slimeBackdropSize[0] = width;
        m_slimeBackdropSize[1] = height;
    }
    if (glCheckFramebufferStatus(GL_DRAW_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE) {
        glDisable(GL_SCISSOR_TEST);
        glBlitFramebuffer(0, 0, int(in.fbSize[0]), int(in.fbSize[1]), 0, 0, width, height,
                          GL_COLOR_BUFFER_BIT, GL_LINEAR);
        glEnable(GL_SCISSOR_TEST);
        in.backTex = m_slimeBackdrop;
        const float* m = in.projection;
        const float uv[9] = {.5f*m[0], .5f*m[1], 0.f, .5f*m[3], .5f*m[4], 0.f,
                             .5f*m[6]+.5f, .5f*m[7]+.5f, 1.f};
        std::copy(uv, uv + 9, in.backUV);
    }
    glBindFramebuffer(GL_READ_FRAMEBUFFER, GLuint(read));
    glBindFramebuffer(GL_DRAW_FRAMEBUFFER, GLuint(draw));
}

void EffectLibrary::draw(Kind k, const FrameInput& in) {
    if (!ready(k, in.shatterReducedMotion) || in.box[2] <= 1 || in.box[3] <= 1) return;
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
        case Kind::SHATTER:
            if (in.shatterReducedMotion) {
                setCommonUniforms(m_fade, in);
                setFxUniforms(m_fade, in, 1, 0, b);
                glUniform1i(glGetUniformLocation(m_fade, "uOutside"), 0);
                glUniform1f(glGetUniformLocation(m_fade, "uWeight"), 1.f - in.progress);
                drawRect(m_fade, b);
            } else {
                setCommonUniforms(m_shatter, in);
                m_shards->draw(m_shatter, in, b);
            }
            break;
        case Kind::SLIME: {
            if (in.progress >= 1.f) break;
            setCommonUniforms(m_slime, in);
            FrameInput slime = in;
            if (in.captureSlimeBackdrop && !in.backTex && in.progress > .06f)
                captureSlimeBackdrop(slime);
            setFxUniforms(m_slime, slime, 0, 0, b);
            const int cuts = std::clamp(in.combo, 1, 3);
            glUniform1f(glGetUniformLocation(m_slime, "uSlashAngle"), in.slashAngle);
            glUniform1i(glGetUniformLocation(m_slime, "uCombo"), cuts);
            glBindVertexArray(0);
            const int layers = cuts + 1;
            const int chipsPerLayer = 6 - cuts;
            const int sprayBeads = 10;
            const int sceneInstances = 1 + layers * (1 + 3 * chipsPerLayer) + cuts + sprayBeads;
            const GLint firstInstance = glGetUniformLocation(m_slime, "uFirstInstance");
            glUniform1i(firstInstance, 0);
            glDrawArraysInstanced(GL_TRIANGLE_FAN, 0, 8, sceneInstances);
            if (in.progress > .55f) {
                // The screen splats bend the already drawn page chunks too.
                if (in.captureSlimeBackdrop && !in.backTex) {
                    captureSlimeBackdrop(slime);
                    setFxUniforms(m_slime, slime, 0, 0, b);
                }
                glUniform1i(firstInstance, sceneInstances);
                glDrawArraysInstanced(GL_TRIANGLE_FAN, 0, 8, 4);
            }
            break;
        }
        case Kind::SMOKE:
            if (in.progress <= 0.f) break;
            setCommonUniforms(m_smoke, in);
            setFxUniforms(m_smoke, in, 0, 0, b);
            glUniform3fv(glGetUniformLocation(m_smoke, "uSmokeMuted"), 1, in.smokeTheme.muted.data());
            glUniform3fv(glGetUniformLocation(m_smoke, "uSmokeSurface"), 1, in.smokeTheme.surface.data());
            glUniform3fv(glGetUniformLocation(m_smoke, "uSmokeAccent"), 1, in.smokeTheme.accent.data());
            glActiveTexture(GL_TEXTURE1);
            glBindTexture(GL_TEXTURE_2D, burn::noiseTexture());
            glUniform1i(glGetUniformLocation(m_smoke, "uFiber"), 1);
            glActiveTexture(GL_TEXTURE0);
            drawRect(m_smoke, b);
            break;
        case Kind::SPIRAL: {
            auto drawSpiralCanvas = [&](float opacity, bool outside) {
                setCommonUniforms(m_fade, in);
                setFxUniforms(m_fade, in, 0, 0, b);
                glUniform1i(glGetUniformLocation(m_fade, "uOutside"), outside);
                glUniform1f(glGetUniformLocation(m_fade, "uWeight"), opacity);
                drawRect(m_fade, b);
            };
            if (in.progress > 0.f && in.progress < 1.f && benchParticles) {
                setCommonUniforms(m_spiral, in);
                setFxUniforms(m_spiral, in, 0, 0, b);
                m_grains->draw(m_spiral,in);
            }
            // The stones themselves become their exact source tiles. Only decorations
            // outside that tessellation need a separate reveal.
            if (in.progress >= 1.f) {
                drawSpiralCanvas(1.f, false);
            }
            else if (in.progress > .64f) {
                drawSpiralCanvas(std::min(1.f,(in.progress-.64f)/.24f), true);
            }
            break;
        }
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
