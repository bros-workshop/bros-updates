// drip effect library: dispatch, bounds, and the drop-in / alternative effects. The burn itself is untouched
// (effect/BurnEffect.cpp + effect/passes/*), it is only called from here.
#include "Effects.hpp"
#include "EclipseFx.hpp"
#include "Pass.hpp"
#include "PebbleMesh.hpp"
#include "Pour.hpp"
#include "ShatterMesh.hpp"
#include "Silk.hpp"
#include "Weave.hpp"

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
    if (k == Kind::SILK || k == Kind::SLEEVE) return silkBounds(k, in, out);
    if (k == Kind::UNRAVEL && !in.plainKnit) {
        // The thread leaves over the side it is pulled to, all the way; the other sides need room to swing.
        const float *b = in.box, room = .15f * std::min(b[2], b[3]) + 40.f * in.scale;
        float        side[4] = {b[0] - .30f * b[2] - room, b[1] - .30f * b[3] - room, b[0] + 1.30f * b[2] + room, b[1] + 1.30f * b[3] + room};
        const Weave  v = weave(in);
        for (int i = 0; i < v.panels; ++i)
            for (int c = 0; c < 2; ++c) {
                if (v.panel[i].down[c] > 0.f) side[c] = 0.f;
                if (v.panel[i].down[c] < 0.f) side[c + 2] = in.fbSize[c];
            }
        for (int c = 0; c < 2; ++c) {
            out[c] = std::clamp(side[c], 0.f, in.fbSize[c]);
            out[c + 2] = std::clamp(side[c + 2], 0.f, in.fbSize[c]) - out[c];
        }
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

// ------------------------------------------------------------------------------------------------ unravel

class UnravelFx {
  public:
    bool init(std::string& err) {
        m_cloth = buildProgram("unravel_cloth.vert", "unravel_cloth.frag", err);
        if (!m_cloth) return false;
        m_yarn = buildProgram("unravel_yarn.vert", "unravel_yarn.frag", err);
        return m_yarn != 0;
    }
    void destroy() {
        glDeleteProgram(m_cloth);
        glDeleteProgram(m_yarn);
        m_cloth = m_yarn = 0;
    }
    void draw(const FrameInput& in, const float bounds[4], bool yarn) {
        // Keep in step with unravel_layout.glsl and unravel_yarn.vert.
        constexpr float pull = .115f, slip = .755f, pace = 1.72f, life = .285f;
        const float w = in.box[2], h = in.box[3], s = std::max(in.scale, .25f);
        const float rows = std::clamp(std::round(h / (10.5f * s)), 8.f, 58.f);
        const float across = std::clamp(std::round(w / (1.24f * h / rows)), 8.f, 116.f);
        auto freed = [&](float p) { return rows * std::pow(std::clamp((p - pull) / (slip - pull), 0.f, 1.f), pace); };
        const float front = freed(in.progress);
        // Toward the nearer edge of the output, so the thread crosses as little of the desktop as it can.
        const float middle = in.box[0] + .5f * w - .5f * in.fbSize[0];
        const float side = std::abs(middle) < 2.f ? (in.seed < .5f ? 1.f : -1.f) : middle > 0.f ? 1.f : -1.f;
        const float exit[2] = {side > 0.f ? in.box[0] + w + .07f * w : in.box[0] - .07f * w, in.box[1] - .36f * h - 130.f * s};
        auto shared = [&](GLuint prog) {
            setCommonUniforms(prog, in);
            setFxUniforms(prog, in, 1, 0, bounds);
            glUniform2f(glGetUniformLocation(prog, "uKnit"), across, rows);
            glUniform2f(glGetUniformLocation(prog, "uExit"), exit[0], exit[1]);
            glUniform1f(glGetUniformLocation(prog, "uSide"), side);
            glUniform1f(glGetUniformLocation(prog, "uFront"), front);
        };
        if (front < rows) {
            shared(m_cloth);
            const float pad = .04f * std::min(w, h);
            const float top = std::floor(front) * h / rows; // whole rows that are gone need no pixels
            const float cloth[4] = {in.box[0] - pad, in.box[1] - pad + top, w + 2.f * pad, h + 2.f * pad - top};
            drawRect(m_cloth, cloth);
        }
        if (front <= 0.f || !yarn) return;
        const int segments = in.quality < .7f ? 8 : 12;
        const int first = static_cast<int>(freed(in.progress - 1.05f * life) * across);
        const int last = static_cast<int>(std::ceil(front * across));
        shared(m_yarn);
        glUniform1i(glGetUniformLocation(m_yarn, "uFirst"), first);
        glUniform1i(glGetUniformLocation(m_yarn, "uSegments"), segments);
        glBindVertexArray(0);
        glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 2 * (segments + 1), last - first);
    }

  private:
    GLuint m_cloth = 0, m_yarn = 0;
};

// ------------------------------------------------------------------------------------------------ freestyle

// Unravel, never the same twice: Weave.hpp decides how this close comes undone, this draws it.
class FreestyleFx {
  public:
    bool init(std::string& err) {
        for (size_t i = 0; i < std::size(m_prog); ++i) {
            m_prog[i] = buildProgram(sources[i][0], sources[i][1], err);
            if (!m_prog[i]) return false;
        }
        return true;
    }
    void destroy() {
        for (auto& p : m_prog) {
            glDeleteProgram(p);
            p = 0;
        }
    }
    static constexpr const char* sources[][2] = {
        {"knit_cloth.vert", "knit_cloth.frag"}, {"knit_yarn.vert", "knit_yarn.frag"}, {"knit_rung.vert", "knit_yarn.frag"},
        {"knit_ball.vert", "knit_ball.frag"},   {"knit_lint.vert", "knit_lint.frag"},
        {"knit_moth.vert", "knit_moth.frag"},
        {"silk_cloth.vert", "silk_cloth.frag"},  {"silk_lay.vert", "silk_lay.frag"},                {"silk_glint.vert", "silk_glint.frag"},
        {"silk_dove.vert", "silk_dove.frag"},
    };

    void draw(const FrameInput& in, const float bounds[4], bool yarn) {
        enum { CLOTH, YARN, RUNG, BALL, LINT, MOTH };
        const Weave v = weave(in);
        const Luck  luck{in.seed};
        const float p = in.progress, size = std::min(in.box[2], in.box[3]), s = std::max(in.scale, .25f);
        const bool  chill = in.quality < .7f;
        auto        at = [](GLuint prog, const char* name) { return glGetUniformLocation(prog, name); };
        auto        front = [&](const Weave::Panel& k, float when) {
            return k.knit[1] * std::pow(std::clamp((when - k.tempo[0]) / (k.tempo[1] - k.tempo[0]), 0.f, 1.f), k.tempo[2]);
        };

        // Where the ball is, when there is one.
        const auto& lead = v.panel[0];
        float       ball[4] = {}, roll[4] = {}, floor_[3] = {};
        if (v.way == Way::BALL) ballAt(v, in, front(lead, p) / lead.knit[1], ball, roll, floor_);

        // The line the last rows end on.
        float hold[4] = {}, path[192] = {};
        if (v.way == Way::HOLD || v.way == Way::WRITE) lineOf(v, in, luck, hold, path);

        auto shared = [&](GLuint prog, const Weave::Panel& k) {
            setCommonUniforms(prog, in);
            setFxUniforms(prog, in, 1, 0, bounds);
            glUniform2fv(at(prog, "uOrigin"), 1, k.origin);
            glUniform2fv(at(prog, "uAlong"), 1, k.along);
            glUniform2fv(at(prog, "uDown"), 1, k.down);
            glUniform2fv(at(prog, "uKnit"), 1, k.knit);
            glUniform2fv(at(prog, "uExit"), 1, v.way == Way::BALL ? ball : k.exit);
            glUniform2fv(at(prog, "uCatch"), 1, v.catchAt);
            glUniform4fv(at(prog, "uTempo"), 1, k.tempo);
            glUniform4fv(at(prog, "uMood"), 1, v.mood);
            glUniform1f(at(prog, "uFront"), front(k, p));
            glUniform1f(at(prog, "uSeam"), v.panels == 2 ? 1.f : 0.f);
            glUniform2fv(at(prog, "uFabric"), 1, v.fabric);
            glUniform3fv(at(prog, "uCellAlong"), 1, k.cellAlong);
            glUniform3fv(at(prog, "uCellRow"), 1, k.cellRow);
            glUniform4fv(at(prog, "uHold"), 1, hold);
            glUniform4fv(at(prog, "uPath"), 48, path);
            float tear[4] = {};
            if (k.torn) {
                const float open = std::clamp((p - .045f) / .17f, 0.f, 1.f), wide = std::clamp((p - .045f) / .27f, 0.f, 1.f);
                const float c = (v.catchAt[1] - k.origin[1]) / k.along[1];
                tear[3] = 1.f;
                tear[0] = c;
                tear[1] = .03f + 1.5f * std::pow(open, 1.7f);
                tear[2] = p > .045f ? size * (.012f * std::min(3.f * open, 1.f) + .110f * wide * wide * (3.f - 2.f * wide)) : 0.f;
            }
            glUniform4fv(at(prog, "uTear"), 1, tear);
        };
        glBindVertexArray(0);

        // The cloth, over its own shadow.
        const GLuint cloth = m_prog[CLOTH];
        const int    nx = chill ? 28 : 44, ny = chill ? 18 : 30;
        for (int shade = p > .02f ? 1 : 0; shade >= 0; --shade)
            for (int i = 0; i < v.panels; ++i) {
                const auto& k = v.panel[i];
                if (front(k, p) >= k.knit[1]) continue;
                shared(cloth, k);
                const float pad = shade ? .03f * size : 2.f;
                // Panels meet without a seam until something parts them.
                const bool  open = k.torn && p > .045f;
                const float edge[4] = {pad, v.way == Way::SNAG && !open ? 0.f : pad, pad, v.panels == 2 && !k.torn ? 0.f : pad};
                glUniform4fv(at(cloth, "uEdge"), 1, edge);
                glUniform2i(at(cloth, "uGrid"), nx, ny);
                glUniform1i(at(cloth, "uShade"), shade);
                glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 2 * (nx + 1), ny);
            }
        if (!yarn || p < .03f) return;

        if (v.way == Way::SNAG && p < .6f) {
            const GLuint rung = m_prog[RUNG];
            for (int shade = 1; shade >= 0; --shade)
                for (int i = 0; i < v.panels; ++i) {
                    shared(rung, v.panel[i]);
                    const int segments = shade ? 4 : 10;
                    glUniform1i(at(rung, "uSegments"), segments);
                    glUniform1i(at(rung, "uShade"), shade);
                    glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 2 * (segments + 1), int(v.panel[i].knit[0]));
                }
        }
        const GLuint thread = m_prog[YARN];
        for (int shade = 1; shade >= 0; --shade)
            for (int i = 0; i < v.panels; ++i) {
                const auto& k = v.panel[i];
                const float loose = front(k, p);
                if (loose <= 0.f) continue;
                shared(thread, k);
                int first = int(front(k, p - 1.3f * k.tempo[3]) * k.knit[0]);
                if (hold[0] > 0.f) first = std::min(first, int((k.knit[1] - hold[0]) * k.knit[0]));
                glUniform1i(at(thread, "uShade"), shade);
                glUniform1i(at(thread, "uWinds"), v.way == Way::BALL ? 1 : 0);
                // It curls over the window's own space, where there is room to see it.
                const float way[2] = {k.exit[0] - k.origin[0] - k.down[0], k.exit[1] - k.origin[1] - k.down[1]};
                const float inside = way[0] * (in.box[1] + .5f * in.box[3] - k.origin[1] - k.down[1]) - way[1] * (in.box[0] + .5f * in.box[2] - k.origin[0] - k.down[0]);
                glUniform1f(at(thread, "uLash"), v.lash ? (inside < 0.f ? -1.f : 1.f) * std::clamp(v.mood[3], .8f, 1.25f) : 0.f);
                // Fresh loops are round and need the most steps; a thread that is pulled out needs few.
                first = std::max(first, 0);
                const int end = int(std::ceil(loose * k.knit[0])), fresh = std::clamp(int(front(k, p - .30f * k.tempo[3]) * k.knit[0]), first, end);
                const int part[3] = {first, fresh, end}, segments[2] = {shade ? 2 : chill ? 6 : 10, shade ? 2 : chill ? 10 : 18};
                for (int half = 0; half < 2; ++half) {
                    if (part[half + 1] <= part[half]) continue;
                    glUniform1i(at(thread, "uFirst"), part[half]);
                    glUniform1i(at(thread, "uSegments"), segments[half]);
                    glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 2 * (segments[half] + 1), part[half + 1] - part[half]);
                }
            }
        if (v.way == Way::BALL && ball[3] > 0.f && ball[2] > 1.f) {
            const GLuint wound = m_prog[BALL];
            shared(wound, lead);
            glUniform4fv(at(wound, "uBall"), 1, ball);
            glUniform4fv(at(wound, "uRoll"), 1, roll);
            glUniform3fv(at(wound, "uFloor"), 1, floor_);
            const float reach = 1.9f * ball[2], rect[4] = {ball[0] - reach, ball[1] - reach, 2.f * reach, std::max(2.f * reach, floor_[0] + .4f * ball[2] - ball[1] + reach)};
            drawRect(wound, rect);
            glBindVertexArray(0);
        }
        const GLuint lint = m_prog[LINT];
        const int    fluff = int((chill ? 50.f : 110.f) * std::clamp(std::sqrt(densityOf(in)), .5f, 1.2f));
        for (int i = 0; i < v.panels; ++i) {
            const auto& k = v.panel[i];
            shared(lint, k);
            const bool  meet = v.way == Way::BOTH, twang = v.way == Way::HOLD;
            const bool  odd = int(k.knit[1]) % 2;
            const float end = v.lash ? (odd ? .94f : .06f) : odd ? .61f : .39f; // the last stitch, or where the cloth is drawn together to
            const float deep = v.lash ? .95f : 1.f;
            const float pop[3] = {twang ? .5f * (path[0] + path[190]) : k.origin[0] + deep * k.down[0] + end * k.along[0],
                                  twang ? .5f * (path[1] + path[191]) : k.origin[1] + deep * k.down[1] + end * k.along[1], meet || v.lash ? k.tempo[1] : twang ? hold[1] : -1.f};
            const float across[2] = {twang ? .5f * (path[190] - path[0]) : .05f * size, twang ? .5f * (path[191] - path[1]) : 0.f};
            glUniform2fv(at(lint, "uAcross"), 1, across);
            glUniform3fv(at(lint, "uBurst"), 1, pop);
            glUniform1i(at(lint, "uCount"), fluff);
            glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, fluff / v.panels);
        }
        if (v.moth && p > .10f) {
            // It climbs out of the hole, finds its wings, and is off over the top.
            const float t = p - .10f, big = std::clamp(.030f * size, 15.f * s, 31.f * s), up = std::pow(std::max(t - .10f, 0.f), 1.35f);
            const float moth[4] = {v.catchAt[0] + size * (.16f * std::sin(13.f * t + 6.f * luck(18)) * std::min(4.f * t, 1.f) * std::exp(-t) + (luck(19) - .5f) * .7f * up) + size * .012f * std::sin(47.f * t),
                                   v.catchAt[1] - size * (.95f * up - .05f * std::sin(19.f * t)) + size * .010f * std::cos(61.f * t), big * (.55f + .45f * std::min(t / .12f, 1.f)),
                                   .55f * std::cos(13.f * t + 6.f * luck(18)) + .16f * std::sin(47.f * t)};
            const float beat = t < .07f ? .12f : .5f + .5f * std::sin(95.f * t);
            const GLuint wings = m_prog[MOTH];
            shared(wings, lead);
            glUniform1f(at(wings, "uBeat"), .10f + .90f * beat);
            glUniform1f(at(wings, "uShown"), std::clamp(t / .03f, 0.f, 1.f) * std::clamp((1.f - p) / .06f, 0.f, 1.f));
            for (int shade = 1; shade >= 0; --shade) {
                const float where[4] = {moth[0] + shade * .55f * big, moth[1] + shade * 1.0f * big, moth[2], moth[3]};
                glUniform4fv(at(wings, "uMoth"), 1, where);
                glUniform1i(at(wings, "uShade"), shade);
                const float all[4] = {0.f, 0.f, 1.f, 1.f};
                drawRect(wings, all);
            }
            glBindVertexArray(0);
        }
    }

  private:
    // It winds up beside the pulled corner, coming down as the page gets shorter; let go, it falls onto the line the
    // window stood on, bounces once, and rolls over the end of it.
    static void ballAt(const Weave& v, const FrameInput& in, float gone, float ball[4], float roll[4], float floor_[3]) {
        const auto& k = v.panel[0];
        const float size = std::min(in.box[2], in.box[3]), p = in.progress, let = k.tempo[1] + .015f;
        const float full = std::max(.120f * size, 24.f * in.scale), side = k.along[0] < 0.f ? 1.f : -1.f;
        const float ground = in.box[1] + in.box[3], end = k.origin[0];
        const float r = full * (.20f + .80f * std::pow(gone, .42f)) * std::clamp((p - .05f) / .05f, 0.f, 1.f);
        const float x0 = end - side * std::max(.17f * in.box[2], 1.2f * full), y0 = in.box[1] + in.box[3] * .06f + full;
        const float hung = y0 + (.46f * in.box[3] - full) * std::pow(gone, 1.4f);
        const float t = std::max(p - let, 0.f), land = .095f, hop = .150f, rest = ground - full;
        const float drop = std::max(rest - (y0 + .46f * in.box[3] - full), 1.f);
        float       x = x0 + size * .012f * std::sin(22.f * p) * (1.f - gone), y = hung, flat = 1.f;
        const float toEnd = std::abs(end - x0), speed = toEnd / (hop + .015f);
        if (t > 0.f) {
            y = y0 + .46f * in.box[3] - full + drop * (t / land) * (t / land);
            if (t > land) {
                const float u = (t - land) / hop;
                y = rest - (u < 1.f ? 4.f * u * (1.f - u) * std::min(.34f * drop, 1.7f * full) : 0.f);
                x += side * speed * (t - land);
                const float past = side * (x - end);
                if (past > 0.f) {
                    const float fall = past / speed;
                    y = rest + drop * .8f * (fall / land) * (fall / land);
                    x += side * past * .6f;
                }
            }
            flat = 1.f - .20f * std::exp(-std::pow((t - land) / .016f, 2.f)) - .07f * std::exp(-std::pow((t - land - hop) / .014f, 2.f))
                 + .07f * std::exp(-std::pow((t - land * .72f) / .03f, 2.f));
            y += full * (1.f - std::min(flat, 1.f));
        }
        ball[0] = x;
        ball[1] = y;
        ball[2] = r;
        const float gonePast = std::max(side * (x - end) - .5f * full, 0.f);
        ball[3] = std::clamp(1.f - gonePast / (1.6f * full), 0.f, 1.f) * (p < 1.f ? 1.f : 0.f);
        roll[0] = 26.f * std::pow(gone, .7f) + side * (x - x0) / full;
        roll[1] = .5f + 9.f * gone;
        roll[2] = flat;
        roll[3] = std::clamp(.085f * full / std::max(r, 1.f), .06f, .2f);
        floor_[0] = ground;
        floor_[1] = t > 0.f && side * (x - end) < 0.f ? std::exp(-std::max(rest - y, 0.f) / (.6f * full)) : 0.f;
        floor_[2] = ball[3];
    }

    // 96 points from the last stitch to the way out: a straight pull, or a word on the way.
    static void lineOf(const Weave& v, const FrameInput& in, const Luck& luck, float hold[4], float path[192]) {
        const auto& k = v.panel[0];
        const bool  odd = int(k.knit[1]) % 2 != 0;
        const float last[2] = {k.origin[0] + k.down[0] + (odd ? k.along[0] : 0.f), k.origin[1] + k.down[1] + (odd ? k.along[1] : 0.f)};
        if (v.way == Way::HOLD) {
            for (int i = 0; i < 96; ++i)
                for (int c = 0; c < 2; ++c) path[2 * i + c] = last[c] + (k.exit[c] - last[c]) * float(i) / 95.f;
            hold[0] = 2.2f;
            hold[1] = k.tempo[1] + .055f;
            hold[2] = k.tempo[1] + luck.in(16, .135f, .165f);
            hold[3] = 1.f;
            return;
        }
        // "bye", in one line, as a hand writes it: x to the right, y up, small letters 1 high.
        static constexpr float word[][2] = {
            {-.35f, .02f}, {.10f, .25f}, {.50f, .95f}, {.86f, 1.85f}, {.74f, 2.28f}, {.48f, 1.98f}, {.38f, 1.10f}, {.40f, .30f}, {.72f, -.02f}, {1.12f, .20f},
            {1.20f, .68f}, {.98f, .96f}, {1.10f, .74f}, {1.48f, .78f}, {1.72f, .98f}, {1.72f, .42f}, {1.92f, .03f}, {2.24f, .16f}, {2.46f, .62f}, {2.52f, .98f},
            {2.50f, .30f}, {2.40f, -.70f}, {2.12f, -1.18f}, {1.84f, -.98f}, {1.98f, -.52f}, {2.56f, .02f}, {3.04f, .38f}, {3.36f, .78f}, {3.20f, 1.04f}, {2.92f, .84f},
            {2.88f, .34f}, {3.16f, .00f}, {3.56f, .10f}, {4.05f, .55f},
        };
        constexpr int points = std::size(word);
        const float   w = in.box[2], h = in.box[3], unit = std::min(.66f * w / 4.4f, .56f * h / 3.5f);
        const float   x0 = in.box[0] + .5f * w - 1.85f * unit, y0 = in.box[1] + .5f * h + .55f * unit;
        // The line leaves the e in a long rising curve.
        constexpr int fine = 12;
        std::array<std::array<float, 2>, (points + 1) * fine> way;
        const auto at = [&](int i) -> std::array<float, 2> {
            if (i < 0) i = 0;
            if (i < points) return {x0 + word[i][0] * unit, y0 - word[i][1] * unit};
            const float bend[2] = {x0 + 5.6f * unit, y0 - 2.4f * unit};
            return i == points ? std::array<float, 2>{bend[0], bend[1]} : std::array<float, 2>{k.exit[0], k.exit[1]};
        };
        float total = 0.f;
        std::array<float, (points + 1) * fine> run{};
        for (int i = 0; i < int(way.size()); ++i) {
            const int   n = i / fine;
            const float t = float(i % fine) / (fine - 1);
            const auto  a = at(n - 1), b = at(n), c = at(n + 1), d = at(n + 2);
            for (int e = 0; e < 2; ++e)
                way[i][e] = .5f * (2.f * b[e] + (c[e] - a[e]) * t + (2.f * a[e] - 5.f * b[e] + 4.f * c[e] - d[e]) * t * t + (3.f * b[e] - a[e] - 3.f * c[e] + d[e]) * t * t * t);
            if (i) total += std::hypot(way[i][0] - way[i - 1][0], way[i][1] - way[i - 1][1]);
            run[i] = total;
        }
        for (int i = 0, j = 1; i < 96; ++i) {
            const float want = total * float(i) / 95.f;
            while (j < int(way.size()) - 1 && run[j] < want) ++j;
            const float f = std::clamp((want - run[j - 1]) / std::max(run[j] - run[j - 1], .001f), 0.f, 1.f);
            for (int e = 0; e < 2; ++e) path[2 * i + e] = way[j - 1][e] + (way[j][e] - way[j - 1][e]) * f;
        }
        hold[0] = std::clamp(total / std::hypot(k.along[0], k.along[1]) * 1.05f, 1.5f, 6.f);
        hold[1] = k.tempo[1] + .085f;
        hold[2] = .80f;
        hold[3] = 0.f;
    }

    GLuint m_prog[std::size(sources)] = {};
};

// ------------------------------------------------------------------------------------------------ library

EffectLibrary::EffectLibrary() :
    m_grains(new PebbleMesh), m_burn(new burn::BurnEffect), m_stardust(new StardustFx), m_portal(new PortalFx), m_liquid(new LiquidFx), m_glitch(new GlitchFx), m_shards(new ShatterMesh), m_unravel(new UnravelFx), m_freestyle(new FreestyleFx), m_eclipse(new EclipseFx), m_silk(new SilkFx), m_pour(new PourFx) {}

EffectLibrary::~EffectLibrary() {
    delete m_grains;
    delete m_shards;
    delete m_unravel;
    delete m_freestyle;
    delete m_eclipse;
    delete m_silk;
    delete m_pour;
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
        {"slime.vert", "slime.frag"},            {"unravel_cloth.vert", "unravel_cloth.frag"},  {"unravel_yarn.vert", "unravel_yarn.frag"},
        {"fx_quad.vert", "weave.frag"},          {"weave_yarn.vert", "unravel_yarn.frag"},
        {"knit_cloth.vert", "knit_cloth.frag"},  {"knit_yarn.vert", "knit_yarn.frag"},          {"knit_rung.vert", "knit_yarn.frag"},
        {"knit_ball.vert", "knit_ball.frag"},    {"knit_lint.vert", "knit_lint.frag"},          {"knit_moth.vert", "knit_moth.frag"},
        {"eclipse_quad.vert", "eclipse_veil.frag"}, {"eclipse_edge.vert", "eclipse_edge.frag"}, {"eclipse_quad.vert", "eclipse_bead.frag"},
        {"eclipse_quad.vert", "eclipse_guest.frag"},
        {"silk_cloth.vert", "silk_cloth.frag"},  {"silk_lay.vert", "silk_lay.frag"},                {"silk_glint.vert", "silk_glint.frag"},
        {"silk_dove.vert", "silk_dove.frag"},
        {PourFx::sources[0][0], PourFx::sources[0][1]}, {PourFx::sources[1][0], PourFx::sources[1][1]}, {PourFx::sources[2][0], PourFx::sources[2][1]},
        {PourFx::sources[3][0], PourFx::sources[3][1]}, {PourFx::sources[4][0], PourFx::sources[4][1]}, {PourFx::sources[5][0], PourFx::sources[5][1]},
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
    one(m_unravel, {Kind::UNRAVEL}, "unravel");
    one(m_eclipse, {Kind::ECLIPSE, Kind::DAYBREAK}, "eclipse");
    one(m_silk, {Kind::SILK, Kind::SLEEVE}, "silk");
    one(m_pour, {Kind::POUR, Kind::NIGHTCAP}, "pour/nightcap");
    if (std::string fe; !m_freestyle->init(fe)) {
        m_freestyle->destroy();
        warnings += "unravel freestyle disabled: " + fe + "\n";
        m_ok[(int)Kind::UNRAVEL] = false;
    }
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
    m_weave = buildProgram("fx_quad.vert", "weave.frag", e);
    if (m_weave) m_weaveYarn = buildProgram("weave_yarn.vert", "unravel_yarn.frag", e);
    m_ok[(int)Kind::WEAVE] = m_weave && m_weaveYarn;
    if (!m_weaveYarn) warnings += "weave disabled: " + e + "\n";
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
    m_unravel->destroy();
    m_freestyle->destroy();
    m_eclipse->destroy();
    m_silk->destroy();
    m_pour->destroy();
    glDeleteProgram(m_shatter);
    m_shatter = 0;
    glDeleteProgram(m_fade);
    glDeleteProgram(m_spiral);
    glDeleteProgram(m_smoke);
    glDeleteProgram(m_weave);
    glDeleteProgram(m_weaveYarn);
    m_weave = m_weaveYarn = 0;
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

void EffectLibrary::prepare(Kind k, const FrameInput& in) {
    if (ready(k) && (k == Kind::SILK || k == Kind::SLEEVE)) m_silk->prepare(k, in);
}

bool EffectLibrary::resting() const {
    return m_ready && (m_silk->holds() || m_pour->holding());
}

void EffectLibrary::rest() {
    if (!m_ready) return;
    m_silk->rest();
    m_pour->rest();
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

void EffectLibrary::keepGround(const FrameInput& in) {
    if (ready(Kind::ECLIPSE)) m_eclipse->keepGround(in);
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
        case Kind::WEAVE: {
            if (in.progress <= 0.f) break;
            // Keep the knit legible on a small window and on a full desktop.
            const float pitch = std::max(13.f * in.scale, std::min(in.box[2], in.box[3]) / 38.f);
            const float columns = std::max(5.f, std::round(in.box[2] / (1.22f * pitch)));
            const float rows = std::max(5.f, std::round(in.box[3] / pitch));
            auto setup = [&](GLuint program) {
                setCommonUniforms(program, in);
                setFxUniforms(program, in, 0, 0, b);
                glUniform2f(glGetUniformLocation(program, "uKnit"), columns, rows);
            };
            setup(m_weave);
            drawRect(m_weave, b);
            if (in.matte || !benchParticles) break;
            setup(m_weaveYarn);
            const int segments = in.quality < .75f ? 64 : 128;
            glUniform1i(glGetUniformLocation(m_weaveYarn, "uSegments"), segments);
            glBindVertexArray(0);
            glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 2 * (segments + 1), 2);
            break;
        }
        case Kind::UNRAVEL:
            if (in.progress >= 1.f) break;
            if (in.plainKnit) m_unravel->draw(in, b, benchParticles);
            else m_freestyle->draw(in, b, benchParticles);
            break;
        case Kind::ECLIPSE:
        case Kind::DAYBREAK: m_eclipse->draw(in, k == Kind::DAYBREAK, b, benchParticles); break;
        case Kind::SILK:
        case Kind::SLEEVE: m_silk->draw(k, in, b, benchParticles); break;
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
        case Kind::POUR:
        case Kind::NIGHTCAP: m_pour->draw(k, in, b); break;
        case Kind::GLITCH:
        case Kind::GLITCH_OUT: m_glitch->draw(k, in); break;
        default: break;
    }
    glDisable(GL_SCISSOR_TEST);
    glBindVertexArray(0);
}

} // namespace drip
