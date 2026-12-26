// Pour (open) and Nightcap (close): a window made of light. Its picture goes through a sheet of moving water that
// folds it into bright lines; opening, the folds slide together into focus, closing, they come apart and the light
// goes back where it came from. glsl/pour_sheet.glsl has the water.
#pragma once

#include "Effects.hpp"
#include "Pass.hpp"

#include <algorithm>
#include <cmath>
#include <iterator>

namespace drip {

inline constexpr float neatSeed = .4427f; // Neat pours the same one every time

inline float pourLuck(float seed, int n) {
    const float v = std::sin(seed * 917.13f + float(n) * 78.233f) * 43758.5453f;
    return v - std::floor(v);
}
// How the light comes this time: a stream, a whirl, rings, or slowly down like honey.
inline int pourWay(float seed) {
    const float v = pourLuck(seed, 4);
    return v < .46f ? 0 : v < .66f ? 1 : v < .85f ? 2 : 3;
}

class PourFx {
  public:
    static constexpr const char* sources[][2] = {
        {"pour_quad.vert", "pour_sheet.frag"}, {"pour_light.vert", "pour_light.frag"}, {"pour_quad.vert", "pour_soft.frag"}, {"pour_quad.vert", "pour_show.frag"},
        {"pour_moth.vert", "pour_moth.frag"},   {"pour_legs.vert", "pour_legs.frag"},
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
        rest();
    }

    bool holding() const { return m_sheet.fbo; }
    // The working pictures are only kept while something pours.
    void rest() {
        for (Target* t : {&m_sheet, &m_folds, &m_soft}) {
            glDeleteFramebuffers(1, &t->fbo);
            glDeleteTextures(2, t->tex);
            *t = {};
        }
    }

    void draw(Kind k, const FrameInput& in, const float rect[4]) {
        const bool  closing = k == Kind::NIGHTCAP;
        const float x = std::clamp(in.progress, 0.f, 1.f), w = in.box[2], h = in.box[3], s = std::max(in.scale, .25f);
        const float along = closing ? 1.f - std::pow(x, 1.45f) : 1.f - std::pow(1.f - x, 1.35f);
        const float unit = 1.07f * std::min(w, h);
        const bool  chill = in.quality < .7f;

        // The window with its border and glow; a snapshot already ends where they do.
        const float pad = closing ? 0.f : 26.f * s;
        const float area[4] = {-pad / w, -pad / h, 1.f + 2.f * pad / w, 1.f + 2.f * pad / h};
        const float cell = std::max(unit / (chill ? 72.f : 100.f), 4.f);
        const int   nx = std::clamp(int((w + 2.f * pad) / cell), 8, 400), ny = std::clamp(int((h + 2.f * pad) / cell), 8, 300);

        GLint draw, read, view[4];
        glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &draw);
        glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &read);
        glGetIntegerv(GL_VIEWPORT, view);
        // Even sizes, so the half-size picture of the folds covers exactly the same place.
        const int   tw = std::max(2, (int(std::ceil(rect[2])) + 1) & ~1), th = std::max(2, (int(std::ceil(rect[3])) + 1) & ~1);
        const bool  made = m_sheet.fit(nx + 1, ny + 1, GL_RGBA32F, GL_R16F, GL_NEAREST)
            && (in.matte || (m_folds.fit(tw / 2, th / 2, GL_RGBA16F, 0, GL_LINEAR) && m_soft.fit(tw / 2, th / 2, GL_RGBA8, 0, GL_LINEAR)));
        if (!made) {
            glBindFramebuffer(GL_DRAW_FRAMEBUFFER, GLuint(draw));
            glBindFramebuffer(GL_READ_FRAMEBUFFER, GLuint(read));
            return;
        }
        const float target[4] = {std::floor(rect[0]), std::floor(rect[1]), float(tw), float(th)};

        const auto  luck = [&](int n) { return pourLuck(in.seed, n); };
        const int   way = in.plainKnit ? 0 : pourWay(in.seed);
        const float at[2] = {in.box[0] + in.impact[0] * w, in.box[1] + in.impact[1] * h};
        const float water[4] = {in.seed * 37.f + (closing ? 2.3f : 0.f), in.seed * 185.f, in.time, 1.f};
        const float flow[4] = {along, .75f, closing ? .85f : way == 1 ? .62f : .50f, in.plainKnit ? .6f : (luck(1) < .5f ? -1.f : 1.f) * (way == 1 ? 3.1f + .9f * luck(2) : .9f + .6f * luck(2))};
        const float bend = .105f * (in.plainKnit ? .60f : .88f + .30f * luck(3));

        auto loc = [](GLuint p, const char* n) { return glGetUniformLocation(p, n); };
        auto sheet = [&](GLuint p) {
            burn::setCommonUniforms(p, in);
            glUniform2f(loc(p, "uGrid"), float(nx), float(ny));
            glUniform4fv(loc(p, "uArea"), 1, area);
            glUniform4f(loc(p, "uPour"), at[0], at[1], unit, bend);
            glUniform4fv(loc(p, "uFlow"), 1, flow);
            glUniform4fv(loc(p, "uWater"), 1, water);
            glUniform2f(loc(p, "uWay"), way == 2 ? 1.f : 0.f, way == 3 ? 1.f : 0.f);
            glUniform4fv(loc(p, "uTarget"), 1, target);
            glUniform1i(loc(p, "uMatte"), in.matte);
        };

        glDisable(GL_SCISSOR_TEST);
        glDisable(GL_BLEND);
        glBindFramebuffer(GL_FRAMEBUFFER, m_sheet.fbo);
        glViewport(0, 0, nx + 1, ny + 1);
        const float whole[4] = {};
        sheet(m_prog[SHEET]);
        burn::drawRect(m_prog[SHEET], whole);

        // The picture goes straight out, sheet over sheet; the folds are gathered at half the size and laid on top.
        const GLuint light = m_prog[LIGHT];
        sheet(light);
        glUniform1i(loc(light, "uSheet"), 1);
        glUniform1i(loc(light, "uArrived"), 2);
        for (int i = 1; i >= 0; --i) {
            glActiveTexture(GLenum(GL_TEXTURE1 + i));
            glBindTexture(GL_TEXTURE_2D, m_sheet.tex[i]);
        }
        glActiveTexture(GL_TEXTURE0);
        glEnable(GL_BLEND);
        auto pour = [&](int colors) {
            glBindVertexArray(0);
            glUniform1i(loc(light, "uColors"), colors);
            glUniform1f(loc(light, "uFine"), colors ? .25f : 1.f);
            glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 2 * (nx + 1), ny * std::max(colors, 1));
        };
        const int colors = chill ? 3 : 5;
        float     glow[9], mixed;
        if (!in.matte) {
            tint(in, glow, mixed);
            glUniform3fv(loc(light, "uGlow"), 3, glow);
            glUniform1f(loc(light, "uMixed"), mixed);
            glBindFramebuffer(GL_FRAMEBUFFER, m_folds.fbo);
            glViewport(0, 0, tw / 2, th / 2);
            glClearColor(0.f, 0.f, 0.f, 0.f);
            glClear(GL_COLOR_BUFFER_BIT);
            glBlendFunc(GL_ONE, GL_ONE);
            pour(colors);
        }
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, GLuint(draw));
        glBindFramebuffer(GL_READ_FRAMEBUFFER, GLuint(read));
        glViewport(view[0], view[1], view[2], view[3]);
        glEnable(GL_SCISSOR_TEST);
        glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
        glUniform4f(loc(light, "uTarget"), 0.f, 0.f, 0.f, 0.f);
        pour(0);
        if (in.matte) return;

        const GLuint soft = m_prog[SOFT];
        glDisable(GL_SCISSOR_TEST);
        glDisable(GL_BLEND);
        glBindFramebuffer(GL_FRAMEBUFFER, m_soft.fbo);
        glViewport(0, 0, tw / 2, th / 2);
        glUseProgram(soft);
        // About how far apart the colors land: they never lie side by side as separate lines.
        const float apart = .09f * .30f * unit * std::pow(1.f - along, 1.7f) / float(colors);
        const float step = std::clamp(.55f * apart, 1.15f, 2.6f);
        glUniform2f(loc(soft, "uStep"), step / float(m_soft.w), step / float(m_soft.h));
        const float heat = closing ? 1.15f * std::min(1.f, (1.f - along) * 5.f) : along < .5f ? 1.f : std::min(1.f, (1.f - along) * 5.f + .5f);
        glUniform1f(loc(soft, "uHeat"), heat * std::min(1.f, along * 6.f + .1f));
        glUniform1i(loc(soft, "uFolds"), 0);
        glBindTexture(GL_TEXTURE_2D, m_folds.tex[0]);
        burn::drawRect(soft, whole);

        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, GLuint(draw));
        glBindFramebuffer(GL_READ_FRAMEBUFFER, GLuint(read));
        glViewport(view[0], view[1], view[2], view[3]);
        glEnable(GL_SCISSOR_TEST);
        glEnable(GL_BLEND);
        glBlendFuncSeparate(GL_ONE, GL_ONE_MINUS_SRC_COLOR, GL_ONE, GL_ONE);
        const GLuint show = m_prog[SHOW];
        burn::setCommonUniforms(show, in);
        glUniform4f(loc(show, "uTarget"), target[0], target[1], 2.f * float(m_soft.w), 2.f * float(m_soft.h));
        glUniform1i(loc(show, "uFolds"), 0);
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, m_soft.tex[0]);
        burn::drawRect(show, rect);
        if (!in.plainKnit) extras(k, in, at, glow, x);
    }

  private:
    enum { SHEET, LIGHT, SOFT, SHOW, MOTH, LEGS };

    void extras(Kind k, const FrameInput& in, const float at[2], const float glow[9], float x) {
        const bool  closing = k == Kind::NIGHTCAP;
        const float w = in.box[2], h = in.box[3], s = std::max(in.scale, .25f);
        const auto  luck = [&](int n) { return pourLuck(in.seed, n); };
        auto        begin = [&](GLuint p) {
            burn::setCommonUniforms(p, in);
            glUniform3fv(glGetUniformLocation(p, "uGlow"), 3, glow);
            glBindVertexArray(burn::quadVAO());
            return [p](const char* n) { return glGetUniformLocation(p, n); };
        };
        // Moths: one leads an opening, a handful leave a closing window.
        const int moths = closing ? (luck(5) < .34f ? 7 + int(5.f * luck(6)) : luck(5) < .55f ? 1 : 0) : luck(5) < .38f ? 1 : 0;
        const float first = closing ? .40f : .12f, last = closing ? .97f : .94f;
        if (moths && std::min(w, h) > 260.f * s && x > first && x < last) {
            // The far corner is where the light gets to last.
            const float corner[2] = {at[0] > in.box[0] + .5f * w ? in.box[0] + .07f * w : in.box[0] + .93f * w, at[1] > in.box[1] + .5f * h ? in.box[1] + .10f * h : in.box[1] + .88f * h};
            const auto  loc = begin(m_prog[MOTH]);
            const float* from = closing ? corner : at;
            const float* to = closing ? at : corner;
            glUniform2f(loc("uFrom"), from[0], from[1]);
            glUniform2f(loc("uTo"), to[0], to[1]);
            glUniform2f(loc("uWhen"), first, last);
            glUniform1f(loc("uSwarm"), moths > 1 ? 1.f : 0.f);
            glUniform1f(loc("uSize"), std::clamp(.060f * std::min(w, h), 28.f * s, 68.f * s));
            glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, moths);
        }
        // Legs: they run down inside the glass once the pour is over.
        if (!closing && x > .52f && luck(7) < .55f && in.quality >= .7f && std::min(w, h) > 260.f * s) {
            const int  legs = std::clamp(int(w / (150.f * s)), 3, 11) - int(2.f * luck(8));
            const auto loc = begin(m_prog[LEGS]);
            glUniform1f(loc("uCount"), float(legs));
            glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, legs);
        }
    }

    struct Target {
        GLuint fbo = 0, tex[2] = {};
        int    w = 0, h = 0;
        bool   fit(int width, int height, GLenum format, GLenum second, GLint filter) {
            // Two windows of different sizes take turns in one frame: it grows to hold either, and rest() lets it go.
            if (w >= width && h >= height) return true;
            width = std::max(w, width);
            height = std::max(h, height);
            glDeleteTextures(2, tex);
            tex[0] = tex[1] = 0;
            if (!fbo) glGenFramebuffers(1, &fbo);
            glBindFramebuffer(GL_FRAMEBUFFER, fbo);
            const GLenum formats[] = {format, second}, both[] = {GL_COLOR_ATTACHMENT0, GL_COLOR_ATTACHMENT1};
            glActiveTexture(GL_TEXTURE1);
            for (int i = 0; i < (second ? 2 : 1); ++i) {
                glGenTextures(1, &tex[i]);
                glBindTexture(GL_TEXTURE_2D, tex[i]);
                glTexStorage2D(GL_TEXTURE_2D, 1, formats[i], width, height);
                glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, filter);
                glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, filter);
                glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
                glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
                glFramebufferTexture2D(GL_FRAMEBUFFER, both[i], GL_TEXTURE_2D, tex[i], 0);
            }
            glActiveTexture(GL_TEXTURE0);
            glDrawBuffers(second ? 2 : 1, both);
            w = width;
            h = height;
            if (glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE) return true;
            w = h = 0;
            return false;
        }
    };

    // The light is the Deck's accent. A Deck of many colors lends the folds some of the others too.
    static void tint(const FrameInput& in, float glow[9], float& mixed) {
        float c[3];
        int   low = 0, high = 0;
        for (int i = 0; i < 3; ++i) {
            const float v = in.smokeTheme.accent[i];
            c[i] = v <= .04045f ? v / 12.92f : std::pow((v + .055f) / 1.055f, 2.4f);
        }
        for (int i = 1; i < 3; ++i) {
            if (c[i] > c[high]) high = i;
            if (c[i] <= c[low]) low = i;
        }
        const float top = std::max(c[high], .05f);
        for (int i = 0; i < 3; ++i) {
            glow[i] = i == high ? 1.f : i == low ? .10f : .28f; // the red end of it
            glow[3 + i] = std::max(c[i] / top, .012f);
            glow[6 + i] = i == low ? .75f : .85f;
        }
        // How far apart the Deck's colors are: one gold family stays gold.
        float spread = 0.f;
        for (int i = 0; i < std::clamp(in.paletteN, 2, 8); ++i) {
            const float* p = in.palette[i];
            const float  most = std::max({p[0], p[1], p[2]}), least = std::min({p[0], p[1], p[2]});
            if (most - least > .35f * most && p[high] < .75f * most) spread += 1.f;
        }
        mixed = std::min(.85f, spread * .3f);
    }

    GLuint m_prog[std::size(sources)] = {};
    Target m_sheet, m_folds, m_soft;
};

} // namespace drip
