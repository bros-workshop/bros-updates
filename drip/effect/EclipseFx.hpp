// Draws one Eclipse (Eclipse.hpp): the window under the moon's edge, the light along that edge, the last bead.
// Only Effects.cpp includes this.
#pragma once

#include "Eclipse.hpp"
#include "Pass.hpp"

namespace drip {

class EclipseFx {
  public:
    static constexpr const char* sources[][2] = {
        {"eclipse_quad.vert", "eclipse_veil.frag"},
        {"eclipse_edge.vert", "eclipse_edge.frag"},
        {"eclipse_quad.vert", "eclipse_bead.frag"},
        {"eclipse_quad.vert", "eclipse_guest.frag"},
    };
    bool init(std::string& err) {
        for (size_t i = 0; i < std::size(m_prog); ++i) {
            m_prog[i] = burn::buildProgram(sources[i][0], sources[i][1], err);
            if (!m_prog[i]) return false;
        }
        return true;
    }
    void destroy() {
        for (auto& p : m_prog) {
            glDeleteProgram(p);
            p = 0;
        }
        glDeleteFramebuffers(1, &m_fbo);
        glDeleteTextures(1, &m_ground);
        m_fbo = m_ground = 0;
        m_size[0] = m_size[1] = 0;
    }

    // Remember what is behind the window, before its glass is frosted: that is what the moon leaves behind.
    void keepGround(const FrameInput& in) {
        m_kept = false;
        const float* m = in.projection;
        float        to[4]; // the window on the target, bottom-left origin
        for (int i = 0; i < 2; ++i) {
            const float x = in.box[0] + i * in.box[2], y = in.box[1] + i * in.box[3];
            to[2 * i] = (.5f * (m[0] * x + m[3] * y + m[6]) + .5f) * in.fbSize[0];
            to[2 * i + 1] = (.5f * (m[1] * x + m[4] * y + m[7]) + .5f) * in.fbSize[1];
        }
        const int x0 = std::clamp(int(std::floor(std::min(to[0], to[2]))), 0, int(in.fbSize[0])), x1 = std::clamp(int(std::ceil(std::max(to[0], to[2]))), 0, int(in.fbSize[0]));
        const int y0 = std::clamp(int(std::floor(std::min(to[1], to[3]))), 0, int(in.fbSize[1])), y1 = std::clamp(int(std::ceil(std::max(to[1], to[3]))), 0, int(in.fbSize[1]));
        const int w = x1 - x0, h = y1 - y0;
        GLint     samples = 0, draw = 0, read = 0;
        glGetIntegerv(GL_SAMPLES, &samples);
        if (w < 1 || h < 1 || samples) return;
        glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &draw);
        glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &read);
        if (!m_fbo) glGenFramebuffers(1, &m_fbo);
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, m_fbo);
        if (w > m_size[0] || h > m_size[1]) {
            glDeleteTextures(1, &m_ground);
            glGenTextures(1, &m_ground);
            glActiveTexture(GL_TEXTURE2);
            glBindTexture(GL_TEXTURE_2D, m_ground);
            m_size[0] = std::max(w, m_size[0]);
            m_size[1] = std::max(h, m_size[1]);
            glTexStorage2D(GL_TEXTURE_2D, 1, GL_RGBA8, m_size[0], m_size[1]);
            for (const GLenum f : {GL_TEXTURE_MIN_FILTER, GL_TEXTURE_MAG_FILTER}) glTexParameteri(GL_TEXTURE_2D, f, GL_LINEAR);
            for (const GLenum c : {GL_TEXTURE_WRAP_S, GL_TEXTURE_WRAP_T}) glTexParameteri(GL_TEXTURE_2D, c, GL_CLAMP_TO_EDGE);
            glFramebufferTexture2D(GL_DRAW_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, m_ground, 0);
            glActiveTexture(GL_TEXTURE0);
        }
        glBindFramebuffer(GL_READ_FRAMEBUFFER, GLuint(draw));
        if (glCheckFramebufferStatus(GL_DRAW_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE && glCheckFramebufferStatus(GL_READ_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE) {
            glDisable(GL_SCISSOR_TEST);
            glBlitFramebuffer(x0, y0, x1, y1, 0, 0, w, h, GL_COLOR_BUFFER_BIT, GL_NEAREST);
            const float sx = .5f * in.fbSize[0] / m_size[0], sy = .5f * in.fbSize[1] / m_size[1];
            const float uv[9] = {sx * m[0], sy * m[1], 0.f, sx * m[3], sy * m[4], 0.f,
                                 sx * (m[6] + 1.f) - float(x0) / m_size[0], sy * (m[7] + 1.f) - float(y0) / m_size[1], 1.f};
            std::copy(uv, uv + 9, m_uv);
            m_kept = true;
        }
        glBindFramebuffer(GL_READ_FRAMEBUFFER, GLuint(read));
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, GLuint(draw));
    }

    void draw(const FrameInput& in, bool opening, const float bounds[4], bool light) {
        const Eclipse e = eclipse(in, opening);
        const float   unit = e.unit;
        const bool    kept = m_kept && !opening;
        m_kept = false;
        const auto place = [](GLuint prog, const char* name) { return glGetUniformLocation(prog, name); };
        const auto shared = [&](GLuint prog) {
            burn::setCommonUniforms(prog, in);
            glUniform1f(place(prog, "uRadius"), in.radius);
            glUniform1f(place(prog, "uRoundPower"), in.roundPower);
            glUniform1i(place(prog, "uMatte"), in.matte);
            glUniform4fv(place(prog, "uFrame"), 1, in.frame);
            glUniform4f(place(prog, "uMoon"), e.moon[0], e.moon[1], e.moon[2], 0.f);
            glUniform4f(place(prog, "uWay"), e.way[0], e.way[1], unit, e.dusk);
            glUniform4f(place(prog, "uLast"), e.last[0], e.last[1], e.reach, e.crown);
            glUniform4f(place(prog, "uTwin"), e.twin[0], e.twin[1], e.twinFlash, e.flash);
            glUniform4f(place(prog, "uTell"), e.covered, e.quiet, float(int(e.guest)), opening ? 1.f : 0.f);
            // A screen edge is no reason to fade; the edge of our own picture is.
            const float far = 4000.f * unit;
            glUniform4f(place(prog, "uEdge"), !opening && bounds[0] <= 0.f ? -far : bounds[0], !opening && bounds[1] <= 0.f ? -far : bounds[1],
                        !opening && bounds[0] + bounds[2] >= in.fbSize[0] ? in.fbSize[0] + far : bounds[0] + bounds[2],
                        !opening && bounds[1] + bounds[3] >= in.fbSize[1] ? in.fbSize[1] + far : bounds[1] + bounds[3]);
        };

        shared(m_prog[VEIL]);
        glUniform1i(place(m_prog[VEIL], "uHasBack"), kept);
        glUniform1i(place(m_prog[VEIL], "uBack"), 2);
        if (kept) {
            glUniformMatrix3fv(place(m_prog[VEIL], "uBackUV"), 1, GL_FALSE, m_uv);
            glActiveTexture(GL_TEXTURE2);
            glBindTexture(GL_TEXTURE_2D, m_ground);
            glActiveTexture(GL_TEXTURE0);
        }
        // An opening window brings its border and shadow with it.
        const float pad = opening ? 1e5f : 0.f;
        const float l = std::max(bounds[0], in.box[0] - pad), t = std::max(bounds[1], in.box[1] - pad);
        const float veil[4] = {l, t, std::min(bounds[0] + bounds[2], in.box[0] + in.box[2] + pad) - l, std::min(bounds[1] + bounds[3], in.box[1] + in.box[3] + pad) - t};
        if (veil[2] > 0.f && veil[3] > 0.f) burn::drawRect(m_prog[VEIL], veil);
        if (in.matte || !light) return;

        // Light over light screens instead of clipping.
        const float inner = 60.f * unit, outer = (e.crown > 0.f ? 40.f + 380.f * e.crown : 75.f) * unit;
        float       from, to;
        if (span(e, bounds, inner, outer, from, to)) {
            const GLuint prog = m_prog[EDGE];
            shared(prog);
            const int segments = 40;
            glUniform1i(place(prog, "uSegments"), segments);
            glUniform4f(place(prog, "uBand"), from, to, inner, outer);
            float arches[12];
            archesOf(e, in, arches);
            glUniform4fv(place(prog, "uArch"), 3, arches);
            glBindVertexArray(0);
            glDrawArrays(GL_TRIANGLE_STRIP, 0, 2 * (segments + 1));
        }
        if (std::max(e.flash, e.twinFlash) > .002f) {
            shared(m_prog[BEAD]);
            const float r = 300.f * unit, x0 = std::min(e.last[0], e.twinFlash > 0.f ? e.twin[0] : e.last[0]) - r, y0 = std::min(e.last[1], e.twinFlash > 0.f ? e.twin[1] : e.last[1]) - r;
            const float x1 = std::max(e.last[0], e.twinFlash > 0.f ? e.twin[0] : e.last[0]) + r, y1 = std::max(e.last[1], e.twinFlash > 0.f ? e.twin[1] : e.last[1]) + r;
            const float spot[4] = {x0, y0, x1 - x0, y1 - y0};
            burn::drawRect(m_prog[BEAD], spot);
        }
        if (e.visit > 0.f && e.visit < 1.f) {
            shared(m_prog[GUEST]);
            guest(e, in);
        }
    }

  private:
    enum { VEIL, EDGE, BEAD, GUEST };

    void guest(const Eclipse& e, const FrameInput& in) {
        constexpr float pi = std::numbers::pi_v<float>;
        const Luck  luck{in.seed};
        const float t = e.visit, unit = e.unit, w = in.box[2], h = in.box[3];
        const float ends = std::clamp(std::min(t, 1.f - t) * 9.f, 0.f, 1.f);
        const float side = luck(40) < .5f ? 1.f : -1.f; // which way round
        const float mid[2] = {in.box[0] + .5f * w, in.box[1] + .5f * h};
        float       x, y, size, ahead, mirror = 1.f, beat = 0.f, around;
        if (e.guest == Guest::HARE) {
            // along the edge, past the last light, in four bounds
            const float at = std::atan2(e.last[1] - e.moon[1], e.last[0] - e.moon[0]);
            const float a = at + side * (-240.f + 540.f * t) * unit / e.moon[2];
            beat = t * 8.f * pi;
            size = 90.f * unit;
            const float r = e.moon[2] + (1.f + 15.f * std::pow(std::max(0.f, -std::sin(beat)), .8f)) * unit;
            x = e.moon[0] + std::cos(a) * r;
            y = e.moon[1] + std::sin(a) * r;
            ahead = a + side * .5f * pi;
            mirror = side; // up is away from the moon
            around = 1.05f * size;
        } else if (e.guest == Guest::BIRDS) {
            // home, across the dark toward the last of the light
            const float dx = e.last[0] - mid[0], dy = e.last[1] - mid[1], d = std::max(std::hypot(dx, dy), 1.f);
            ahead = std::atan2(dy, dx) - side * .45f;
            size = 430.f * unit;
            const float run = d * (.55f + .75f * t), off = side * (.30f - .42f * t) * std::min(d, 700.f * unit);
            x = mid[0] + dx / d * run - dy / d * off;
            y = mid[1] + dy / d * run + dx / d * off;
            mirror = std::cos(ahead) < 0.f ? -1.f : 1.f;
            around = .85f * size;
        } else {
            // out of the far corner of the dark
            size = std::min(.45f * std::hypot(w, h), 620.f * unit);
            ahead = std::atan2(-e.way[1], -e.way[0]) + side * luck.in(41, .5f, .95f);
            x = mid[0] + luck.in(42, -.18f, .18f) * w - std::cos(ahead) * .35f * size;
            y = mid[1] + luck.in(43, -.18f, .18f) * h - std::sin(ahead) * .35f * size;
            around = 1.2f * size;
        }
        const GLuint prog = m_prog[GUEST];
        glUniform4f(glGetUniformLocation(prog, "uGuest"), x, y, size, ends);
        glUniform4f(glGetUniformLocation(prog, "uPose"), ahead, t, mirror, beat);
        const float rect[4] = {x - around, y - around, 2.f * around, 2.f * around};
        burn::drawRect(prog, rect);
    }

    // The stretch of the moon's edge, with its light, that can touch `rect`. Angles from the way it goes.
    static bool span(const Eclipse& e, const float rect[4], float inner, float outer, float& from, float& to) {
        constexpr int steps = 240;
        constexpr float most = .75f * std::numbers::pi_v<float>;
        from = most;
        to = -most;
        for (int i = 0; i <= steps; ++i) {
            const float a = most * (2.f * i / steps - 1.f), c = std::cos(a), s = std::sin(a);
            const float d[2] = {e.way[0] * c - e.way[1] * s, e.way[1] * c + e.way[0] * s};
            for (float r = e.moon[2] - inner; r <= e.moon[2] + outer; r += (inner + outer) / 6.01f) {
                const float x = e.moon[0] + d[0] * r, y = e.moon[1] + d[1] * r;
                if (x < rect[0] || y < rect[1] || x > rect[0] + rect[2] || y > rect[1] + rect[3]) continue;
                from = std::min(from, a);
                to = std::max(to, a);
                break;
            }
        }
        const float step = 2.f * most / steps;
        from = std::max(from - step, -most);
        to = std::min(to + step, most);
        return to > from;
    }

    // Up to three arches of fire on the limb near the last corner; a FLARE lets one of them go.
    static void archesOf(const Eclipse& e, const FrameInput& in, float out[12]) {
        const Luck  luck{in.seed};
        const float at = std::atan2(e.way[0] * (e.last[1] - e.moon[1]) - e.way[1] * (e.last[0] - e.moon[0]),
                                    e.way[0] * (e.last[0] - e.moon[0]) + e.way[1] * (e.last[1] - e.moon[1])) * e.moon[2];
        const int   many = luck(20) < .25f ? 1 : luck(20) < .75f ? 2 : 3;
        for (int i = 0; i < 3; ++i) {
            const bool  goes = e.guest == Guest::FLARE && i == 0;
            const float age = goes ? std::clamp((e.covered - .90f) / .36f, 0.f, 1.f) : 0.f;
            const float side = (i + int(luck(21) * 2.f)) % 2 ? 1.f : -1.f;
            out[4 * i] = at + side * luck.in(22 + i, 60.f, 190.f) * e.unit * (i == 2 ? 1.8f : 1.f);
            out[4 * i + 1] = luck.in(26 + i, 10.f, 24.f) * (goes ? 1.5f + 1.2f * age : 1.f);
            out[4 * i + 2] = luck.in(30 + i, 16.f, 44.f) * (goes ? 1.4f + 3.2f * age * age : 1.f);
            out[4 * i + 3] = i < many || goes ? .9f * e.crown * (goes ? 1.5f * (1.f - age * age) : 1.f) : 0.f;
        }
    }

    GLuint m_prog[std::size(sources)] = {};
    GLuint m_fbo = 0, m_ground = 0;
    int    m_size[2] = {};
    float  m_uv[9] = {};
    bool   m_kept = false;
};

} // namespace drip
