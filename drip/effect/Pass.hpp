// Shared helpers and the three pass interfaces. Each pass lives in effect/passes/<name>.cpp and
// owns its own GLSL files in effect/glsl/. Passes may keep private GL objects (programs, buffers,
// VAOs) created in init() and freed in destroy().
#pragma once

#include "BurnEffect.hpp"
#include <atomic>
#include <string>

namespace burn {

// Embedded GLSL source by file name (e.g. "surface.frag"), generated at build time from effect/glsl/.
// Returns nullptr if missing.
const char* shaderSource(const char* name);

// Compile + link "#version 300 es" + common.glsl + <vert file> and the same for <frag file>.
// Returns 0 and fills err on failure.
// `defines` is inserted right after the #version line (e.g. "#define DRIP_FIRE 1\n").
GLuint buildProgram(const char* vertName, const char* fragName, std::string& err, const std::string& defines = "");

// Build a program ahead of time on another context of the same share group. The next buildProgram() with the
// same arguments takes it. A program that fails here is built, and its error reported, by that call.
void stockProgram(const char* vertName, const char* fragName);
inline std::atomic<size_t> stockNext = 0;  // the next program of EffectLibrary::prebuild() nobody has started on
void dropStock();  // delete what nobody took

// Upload the uniforms declared in common.glsl (uProjection, uTexUV, uBox, uFbSize, uProgress,
// uTime, uSeed, uAlpha, uScale, uWindow=unit 0) and bind the window texture to unit 0.
void setCommonUniforms(GLuint prog, const FrameInput& in);

// Draw a quad covering rect (fb px x,y,w,h) with `prog` (which must use quad.vert or declare
// `layout(location=0) in vec2 aCorner;` and `uniform vec4 uRect;`). Sets uRect itself.
void drawRect(GLuint prog, const float rect[4]);

// Shared VAO with 4 vertices (0,0),(1,0),(0,1),(1,1) at attribute location 0 for TRIANGLE_STRIP.
// Also usable for instanced particles (glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, n)).
GLuint quadVAO();
GLuint noiseTexture();  // tiled FBM shared with Smoke

// Fire color variants are compile-time (DRIP_FIRE, see common.glsl): every pass keeps one program per
// variant, built on first use. Variant 0 (inferno) is the approved look and is always built by init().
inline int fireIndex(int fire) { return fire < 0 || fire >= kFireVariants ? 0 : fire; }
std::string fireDefines(int fire);

class SurfacePass {
  public:
    bool init(std::string& err, int fire = 0);
    bool has(int fire) const { return m_prog[fireIndex(fire)] != 0; }
    void destroy();
    void draw(const FrameInput& in);  // the window itself: scorch, char, glowing rim, holes
  private:
    GLuint m_prog[kFireVariants] = {};
};

class FlamesPass {
  public:
    bool init(std::string& err, int fire = 0);
    bool has(int fire) const { return m_progFront[fireIndex(fire)] != 0; }
    void destroy();
    void drawBack(const FrameInput& in);   // behind particles: smoke
    void drawFront(const FrameInput& in);  // on top of everything: flames, hot glow
  private:
    GLuint m_progBack[kFireVariants] = {}, m_progFront[kFireVariants] = {};
};

class ParticlesPass {
  public:
    bool init(std::string& err, int fire = 0);
    bool has(int fire) const { return m_prog[fireIndex(fire)] != 0; }
    void destroy();
    void draw(const FrameInput& in);  // ash scraps carrying window content + embers/sparks
  private:
    GLuint m_prog[kFireVariants] = {};
};

} // namespace burn
