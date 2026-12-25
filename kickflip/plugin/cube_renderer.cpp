#include "cube_renderer.hpp"
#include "gl_state.hpp"
#include "shaders.hpp"
#include "../../core/lib/gl_program.h"
#include "../../core/lib/gl_shared_context.hpp"

#include <EGL/egl.h>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <format>
#include <utility>
#include <sys/stat.h>

#ifndef GL_TIME_ELAPSED_EXT
#define GL_TIME_ELAPSED_EXT 0x88BF
#endif
#ifndef GL_GPU_DISJOINT_EXT
#define GL_GPU_DISJOINT_EXT 0x8FBB
#endif

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip {

    namespace {
        using PFNGETQUERYOBJECTUI64V = void (*)(GLuint, GLenum, uint64_t*);
        PFNGETQUERYOBJECTUI64V g_getQueryObjectui64v = nullptr;

        GLuint link(const char* vs, const char* fs, std::string& err) {
            char log[2048] = {};
            GLuint p = bros_link_program(vs, fs, nullptr, log, sizeof log);
            if (!p) err = std::format("cube shader failed: {}", log);
            return p;
        }

        void setRainbow(GLint locArr, GLint locN) {
            int        n   = 0;
            const auto& RB = config::rainbow(n);
            float      buf[24];
            for (int i = 0; i < 8; ++i) {
                const auto& C  = RB[std::min(i, n - 1)];
                buf[i * 3 + 0] = C.r;
                buf[i * 3 + 1] = C.g;
                buf[i * 3 + 2] = C.b;
            }
            glUniform3fv(locArr, 8, buf);
            glUniform1i(locN, n);
        }

        int backdropMode() {
            switch (config::backdrop()) {
                case config::eBackdrop::STARFIELD: return 0;
                case config::eBackdrop::AURORA: return 1;
                case config::eBackdrop::GRID: return 2;
                case config::eBackdrop::WALLPAPER: return 3;
                case config::eBackdrop::SOLID: return 4;
                case config::eBackdrop::EMBERS: return 5;
                case config::eBackdrop::RAIN: return 6;
            }
            return 0;
        }

        // procedural backdrops are rendered once into the cache and panned
        bool cachedMode(int mode) {
            return mode <= 2 || mode == 5 || mode == 6;
        }
    }

    CCubeRenderer::~CCubeRenderer() {
        // GL objects must be freed via destroy() with the context current; a leak here is harmless at exit
    }

    namespace {
        GLuint faceProgram(std::string& err) {
            const std::string FS = std::string{shaders::FACE_FS_HEAD} + shaders::SCANLINES_GLSL + shaders::FACE_FS_BODY;
            return link(shaders::FACE_VS, FS.c_str(), err);
        }
        GLuint backdropProgram(std::string& err) {
            return link(shaders::BACKDROP_VS, shaders::BACKDROP_FS, err);
        }
        GLuint blitProgram(std::string& err) {
            return link(shaders::BACKDROP_VS, shaders::BLIT_FS, err);
        }
        GLuint raysProgram(std::string& err) {
            const std::string FS = std::string{shaders::FACE_FS_HEAD} + shaders::SCANLINES_GLSL + shaders::RAYS_FS_BODY;
            return link(shaders::BACKDROP_VS, FS.c_str(), err);
        }
        constexpr std::array PROGRAMS = {faceProgram, backdropProgram, blitProgram, raysProgram};
    }

    void CCubeRenderer::prepare() {
        if (m_ready || m_worker.joinable())
            return;
        const EGLDisplay DISPLAY = eglGetCurrentDisplay();
        const EGLContext CONTEXT = bros::sharedContext(DISPLAY, eglGetCurrentContext());
        if (CONTEXT == EGL_NO_CONTEXT)
            return; // init() builds them on the first swipe
        try {
            m_worker = std::jthread([this, DISPLAY, CONTEXT](std::stop_token stop) {
                if (eglBindAPI(EGL_OPENGL_ES_API) && eglMakeCurrent(DISPLAY, EGL_NO_SURFACE, EGL_NO_SURFACE, CONTEXT)) {
                    try {
                        for (size_t i = 0; i < PROGRAMS.size() && !stop.stop_requested(); ++i) {
                            std::string err; // init() tries again and reports it
                            m_prepared[i] = PROGRAMS[i](err);
                        }
                    } catch (...) {}
                    glFinish(); // complete the shared programs before the compositor takes them
                    eglMakeCurrent(DISPLAY, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
                }
                eglDestroyContext(DISPLAY, CONTEXT);
                eglReleaseThread();
            });
        } catch (...) { eglDestroyContext(DISPLAY, CONTEXT); }
    }

    void CCubeRenderer::finishPrepare() {
        if (m_worker.joinable())
            m_worker.join();
    }

    bool CCubeRenderer::init(std::string& err) {
        if (m_ready)
            return true;
        finishPrepare();
        CGLStateGuard guard;
        const auto    program = [&](size_t i) {
            const GLuint READY = std::exchange(m_prepared[i], 0);
            return READY ? READY : PROGRAMS[i](err);
        };
        m_faceProg = program(0);
        if (!m_faceProg)
            return false;
        m_bdProg = program(1);
        if (!m_bdProg) {
            destroy();
            return false;
        }
        m_blitProg = program(2);
        if (!m_blitProg) {
            destroy();
            return false;
        }
        m_raysProg = program(3);
        if (!m_raysProg) {
            destroy();
            return false;
        }

        auto U = [](GLuint p, const char* n) { return glGetUniformLocation(p, n); };
        m_fu   = {U(m_faceProg, "uTex"),    U(m_faceProg, "uPass"),   U(m_faceProg, "uNormal"), U(m_faceProg, "uK"),    U(m_faceProg, "uShade"),
                  U(m_faceProg, "uShine"),  U(m_faceProg, "uGlow"),   U(m_faceProg, "uReflect"), U(m_faceProg, "uFacePx"), U(m_faceProg, "uTime"),
                  U(m_faceProg, "uSeed"),   U(m_faceProg, "uRainbow"), U(m_faceProg, "uRainbowN"), U(m_faceProg, "uAngle"),
                  U(m_faceProg, "uScale"),  U(m_faceProg, "uScanAxis"), U(m_faceProg, "uHolo"), U(m_faceProg, "uRight"),
                  U(m_faceProg, "uBefore"), U(m_faceProg, "uBeforeMix")};
        m_ru   = {U(m_raysProg, "uRes"),   U(m_raysProg, "uSeg"),  U(m_raysProg, "uInfo"), U(m_raysProg, "uCenter"),
                  U(m_raysProg, "uK"),     U(m_raysProg, "uRays"), U(m_raysProg, "uMix"),  U(m_raysProg, "uTime"),    U(m_raysProg, "uSpin"),
                  U(m_raysProg, "uScale"), U(m_raysProg, "uScanAxis"), U(m_raysProg, "uRainbow"), U(m_raysProg, "uRainbowN"), U(m_raysProg, "uAmbient")};
        m_bu   = {U(m_bdProg, "uMode"), U(m_bdProg, "uRes"), U(m_bdProg, "uTime"), U(m_bdProg, "uSpin"), U(m_bdProg, "uK"),       U(m_bdProg, "uBg"),
                  U(m_bdProg, "uC1"),   U(m_bdProg, "uC2"),  U(m_bdProg, "uRainbow"), U(m_bdProg, "uRainbowN"), U(m_bdProg, "uTex")};
        m_blu  = {U(m_blitProg, "uTex"), U(m_blitProg, "uOffset"), U(m_blitProg, "uScale")};

        glGenVertexArrays(1, &m_vao);
        glGenBuffers(1, &m_vbo);
        glBindVertexArray(m_vao);
        glBindBuffer(GL_ARRAY_BUFFER, m_vbo);
        constexpr GLsizei STRIDE = 9 * sizeof(float);
        glEnableVertexAttribArray(0);
        glVertexAttribPointer(0, 4, GL_FLOAT, GL_FALSE, STRIDE, (void*)0);
        glEnableVertexAttribArray(1);
        glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, STRIDE, (void*)(4 * sizeof(float)));
        glEnableVertexAttribArray(2);
        glVertexAttribPointer(2, 3, GL_FLOAT, GL_FALSE, STRIDE, (void*)(6 * sizeof(float)));
        glBindVertexArray(0);

        // GPU timers
        const char* EXT = (const char*)glGetString(GL_EXTENSIONS);
        m_timerOk       = EXT && std::strstr(EXT, "GL_EXT_disjoint_timer_query");
        if (m_timerOk) {
            g_getQueryObjectui64v = (PFNGETQUERYOBJECTUI64V)eglGetProcAddress("glGetQueryObjectui64vEXT");
            for (auto& q : m_queries)
                glGenQueries(1, &q.id);
            glGetError();
        }

        if (const GLenum E = glGetError(); E != GL_NO_ERROR) {
            err = std::format("GL error 0x{:x} during init", (unsigned)E);
            destroy();
            return false;
        }
        m_ready = true;
        return true;
    }

    void CCubeRenderer::destroy() {
        m_worker.request_stop();
        finishPrepare();
        for (auto& program : m_prepared)
            glDeleteProgram(std::exchange(program, 0));
        dropBackdrop();
        if (m_faceProg)
            glDeleteProgram(m_faceProg);
        if (m_bdProg)
            glDeleteProgram(m_bdProg);
        if (m_blitProg)
            glDeleteProgram(m_blitProg);
        if (m_raysProg)
            glDeleteProgram(m_raysProg);
        if (m_vbo)
            glDeleteBuffers(1, &m_vbo);
        if (m_vao)
            glDeleteVertexArrays(1, &m_vao);
        for (auto& q : m_queries) {
            if (q.id)
                glDeleteQueries(1, &q.id);
            q = {};
        }
        m_faceProg = m_bdProg = m_blitProg = m_raysProg = m_vbo = m_vao = 0;
        m_ready                                          = false;
    }

    void CCubeRenderer::dropBackdrop() {
        if (m_bdFbo)
            glDeleteFramebuffers(1, &m_bdFbo);
        if (m_bdTex)
            glDeleteTextures(1, &m_bdTex);
        m_bdFbo = m_bdTex = 0;
        m_bdW = m_bdH = 0;
        m_bdKey.clear();
    }

    // backdrop cache: procedural modes are expensive per pixel (fbm + 3 star layers), so render them once
    // per transition size/palette into a slightly oversized texture and pan it for parallax.
    bool CCubeRenderer::renderBackdropCache(const SCubeFrame& f, int mode) {
        constexpr double MARGIN = 1.06; // 6 % wider than the screen: room for the parallax pan
        const int        W      = std::max(16, (int)std::lround(f.W * MARGIN));
        const int        H      = std::max(16, (int)std::lround(f.H));
        const auto       BG = config::bg(), C1 = config::accent(), C2 = config::accent2();
        int              n  = 0;
        const auto&      RB = config::rainbow(n);
        std::string      key = std::format("{}x{} m{} {:.3f}{:.3f}{:.3f} {:.3f}{:.3f}{:.3f} {:.3f}{:.3f}{:.3f} {} {:.3f}", W, H, mode, BG.r, BG.g, BG.b, C1.r, C1.g, C1.b, C2.r,
                                          C2.g, C2.b, n, RB[0].r + RB[n - 1].g);
        if (m_bdTex && key == m_bdKey)
            return true;
        dropBackdrop();

        glGenTextures(1, &m_bdTex);
        glBindTexture(GL_TEXTURE_2D, m_bdTex);
        glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, W, H, 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
        glGenFramebuffers(1, &m_bdFbo);
        glBindFramebuffer(GL_FRAMEBUFFER, m_bdFbo);
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, m_bdTex, 0);
        if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE) {
            dropBackdrop();
            return false;
        }
        glViewport(0, 0, W, H);
        glDisable(GL_BLEND);
        glDisable(GL_SCISSOR_TEST);
        glUseProgram(m_bdProg);
        glUniform1i(m_bu.mode, mode);
        glUniform2f(m_bu.res, (float)W, (float)H);
        glUniform1f(m_bu.time, 0.F);
        glUniform1f(m_bu.spin, 0.F);
        glUniform1f(m_bu.k, 1.F);
        glUniform3f(m_bu.bg, BG.r, BG.g, BG.b);
        glUniform3f(m_bu.c1, C1.r, C1.g, C1.b);
        glUniform3f(m_bu.c2, C2.r, C2.g, C2.b);
        setRainbow(m_bu.rainbow, m_bu.rainbowN);
        glUniform1i(m_bu.tex, 0);
        // clip-space quad; uv top-left origin (clip y = +1 is uv.y = 0)
        const float Q[] = {-1, 1, 0, 1, 0, 0, 0, 0, 0, 1, 1, 0, 1, 1, 0, 0, 0, 0, -1, -1, 0, 1, 0, 1, 0, 0, 0, 1, -1, 0, 1, 1, 1, 0, 0, 0};
        glBindVertexArray(m_vao);
        glBindBuffer(GL_ARRAY_BUFFER, m_vbo);
        glBufferData(GL_ARRAY_BUFFER, sizeof(Q), Q, GL_STREAM_DRAW);
        glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
        m_bdW   = W;
        m_bdH   = H;
        m_bdKey = key;
        return true;
    }

    void CCubeRenderer::pushQuad(std::vector<float>& v, const std::array<std::array<double, 3>, 4>& cam, const std::array<std::array<float, 2>, 4>& uv,
                                 const SCubeFrame& f) const {
        const auto& M = f.pxToClip;
        for (int i = 0; i < 4; ++i) {
            const double X = cam[i][0], Y = cam[i][1], Z = cam[i][2];
            const double DEPTH = std::max(-Z, 1.0);
            const double PX    = f.W / 2.0 * DEPTH + f.focal * X; // = px * depth
            const double PY    = f.H / 2.0 * DEPTH - f.focal * Y;
            const double CX    = M[0] * PX + M[1] * PY + M[2] * DEPTH;
            const double CY    = M[3] * PX + M[4] * PY + M[5] * DEPTH;
            const double CW    = M[6] * PX + M[7] * PY + M[8] * DEPTH;
            v.insert(v.end(), {(float)CX, (float)CY, 0.F, (float)CW, uv[i][0], uv[i][1], (float)X, (float)Y, (float)Z});
        }
    }

    void CCubeRenderer::draw(const SCubeFrame& f) {
        if (!m_ready || f.W < 2 || f.H < 2)
            return;

        CGLStateGuard guard;
        GLint         prevFbo = 0;
        glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &prevFbo);
        GLint vp[4];
        glGetIntegerv(GL_VIEWPORT, vp);
        CGLStateGuard::prepareForEffect();
        glDisable(GL_SCISSOR_TEST);

        const int MODE = backdropMode();

        // ---- 1. backdrop
        if (cachedMode(MODE)) {
            if (renderBackdropCache(f, MODE)) {
                glBindFramebuffer(GL_DRAW_FRAMEBUFFER, (GLuint)prevFbo);
                glViewport(vp[0], vp[1], vp[2], vp[3]);
            }
        }
        glBindVertexArray(m_vao);
        glBindBuffer(GL_ARRAY_BUFFER, m_vbo);

        std::vector<float> verts;
        verts.reserve(9 * 4 * 16);
        // screen quad in px through the target projection (works for any monitor transform)
        auto screenQuad = [&](std::vector<float>& out) {
            const double C[4][2]  = {{0, 0}, {f.W, 0}, {0, f.H}, {f.W, f.H}};
            const auto&  M        = f.pxToClip;
            for (const auto& c : C) {
                out.insert(out.end(), {(float)(M[0] * c[0] + M[1] * c[1] + M[2]), (float)(M[3] * c[0] + M[4] * c[1] + M[5]), 0.F,
                                       (float)(M[6] * c[0] + M[7] * c[1] + M[8]), (float)(c[0] / f.W), (float)(c[1] / f.H), 0.F, 0.F, 0.F});
            }
        };

        glDisable(GL_BLEND);
        if (cachedMode(MODE) && m_bdTex) {
            glUseProgram(m_blitProg);
            glActiveTexture(GL_TEXTURE0);
            glBindTexture(GL_TEXTURE_2D, m_bdTex);
            glUniform1i(m_blu.tex, 0);
            const double SCALE_X = f.W / (double)m_bdW; // fraction of the cache visible horizontally
            const double PAN     = std::clamp(-f.spin * 0.012, -0.5, 0.5);
            const double MAXPAN  = (1.0 - SCALE_X) / 2.0;
            glUniform2f(m_blu.offset, (float)std::clamp(std::fmod(PAN, 1.0) * MAXPAN * 2.0, -MAXPAN, MAXPAN), 0.F);
            glUniform2f(m_blu.scale, (float)SCALE_X, 1.F);
            verts.clear();
            screenQuad(verts);
            glBufferData(GL_ARRAY_BUFFER, verts.size() * sizeof(float), verts.data(), GL_STREAM_DRAW);
            glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
        } else {
            glUseProgram(m_bdProg);
            const auto BG = config::bg(), C1 = config::accent(), C2 = config::accent2();
            glUniform1i(m_bu.mode, (MODE == 3 || MODE == 4) ? MODE : 4);
            glUniform2f(m_bu.res, (float)f.W, (float)f.H);
            glUniform1f(m_bu.time, (float)f.time);
            glUniform1f(m_bu.spin, (float)f.spin);
            glUniform1f(m_bu.k, (float)f.k);
            glUniform3f(m_bu.bg, BG.r, BG.g, BG.b);
            glUniform3f(m_bu.c1, C1.r, C1.g, C1.b);
            glUniform3f(m_bu.c2, C2.r, C2.g, C2.b);
            setRainbow(m_bu.rainbow, m_bu.rainbowN);
            glActiveTexture(GL_TEXTURE0);
            glBindTexture(GL_TEXTURE_2D, f.wallpaperTex);
            glUniform1i(m_bu.tex, 0);
            verts.clear();
            screenQuad(verts);
            glBufferData(GL_ARRAY_BUFFER, verts.size() * sizeof(float), verts.data(), GL_STREAM_DRAW);
            glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
        }

        // ---- 2. geometry of the visible faces
        // inradius: a cube's half width, or the N-sided prism's (N = 2: a card, both faces in one plane)
        const double A     = f.ringN >= 2 ? (f.ringN == 2 ? 0.0 : (f.W / 2.0) / std::tan(std::numbers::pi / f.ringN)) : f.W / 2.0;
        const double CZ    = -(f.focal + f.pullback + A); // cube center depth
        const double DIST  = -CZ;
        struct SVis {
            const SFaceDraw* face;
            double           cz;
            std::array<std::array<double, 3>, 4> corners; // TL, TR, BL, BR
            std::array<double, 3> n;
        };
        std::vector<SVis> vis;
        for (const auto& fd : f.faces) {
            const double PHI = fd.angle;
            if (!fd.tex || -A + DIST * std::cos(PHI) <= 0.5) // back-facing or edge-on
                continue;
            const double S = std::sin(PHI), C = std::cos(PHI);
            const double CX = A * S, CZF = CZ + A * C;
            const double RX = C, RZ = -S;
            SVis v{&fd, CZF, {}, {S, 0, C}};
            const double US[2] = {-0.5, 0.5}, VS[2] = {0.5, -0.5}; // u: left/right, v: top/bottom (y up)
            int          idx   = 0;
            for (int yi = 0; yi < 2; ++yi)
                for (int xi = 0; xi < 2; ++xi)
                    v.corners[idx++] = {CX + US[xi] * f.W * RX, VS[yi] * f.H, CZF + US[xi] * f.W * RZ};
            vis.push_back(v);
        }
        std::ranges::sort(vis, [](const SVis& a, const SVis& b) { return a.cz < b.cz; }); // far first

        glUseProgram(m_faceProg);
        glUniform1i(m_fu.tex, 0);
        glUniform1i(m_fu.before, 1);
        const auto bindFace = [this](const SFaceDraw& face) {
            glUniform1f(m_fu.beforeMix, face.before ? face.beforeMix : 0.F);
            if (face.before) {
                glActiveTexture(GL_TEXTURE1);
                glBindTexture(GL_TEXTURE_2D, face.before);
                glActiveTexture(GL_TEXTURE0);
            }
            glBindTexture(GL_TEXTURE_2D, face.tex);
        };
        glUniform1f(m_fu.k, (float)f.k);
        glUniform1f(m_fu.shade, 1.F);
        glUniform1f(m_fu.shine, (float)config::shine());
        glUniform1f(m_fu.glow, (float)config::glow());
        glUniform1f(m_fu.reflect, (float)config::reflection());
        glUniform2f(m_fu.facePx, (float)f.W, (float)f.H);
        glUniform1f(m_fu.time, (float)f.time);
        glUniform1f(m_fu.scale, (float)std::clamp(f.scale, 0.25, 8.0));
        glUniform1f(m_fu.holo, (float)f.holo);
        // scanlines follow the user's rows: whichever framebuffer axis logical y maps to. (Measured: Hyprland 0.57
        // renders into a work buffer in logical orientation, so even a 90-degree output wants fb y; reading it off
        // the projection keeps that right whatever the target is.)
        glUniform1i(m_fu.scanAxis, std::abs(f.pxToClip[1]) > std::abs(f.pxToClip[4]) ? 1 : 0);
        setRainbow(m_fu.rainbow, m_fu.rainbowN);
        glActiveTexture(GL_TEXTURE0);

        const std::array<std::array<float, 2>, 4> UV  = {{{0, 0}, {1, 0}, {0, 1}, {1, 1}}};

        // ---- 3. floor reflection (below the cube, only visible once it pulled back)
        glEnable(GL_BLEND);
        glBlendFuncSeparate(GL_ONE, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
        glBlendEquation(GL_FUNC_ADD);
        if (config::reflection() > 0.0 && f.k > 0.01) {
            glUniform1i(m_fu.pass, 2);
            // only the part of each mirrored face the fade can show (v in [0.42, 1], next to the floor line)
            constexpr float V0 = 0.42F;
            for (const auto& v : vis) {
                const double PHI = v.face->angle, S = std::sin(PHI), C = std::cos(PHI);
                auto         pt  = [&](double u, double vv) -> std::array<double, 3> {
                    const double X = (u - 0.5) * f.W;
                    return {A * S + X * C, -f.H - (0.5 - vv) * f.H, CZ + A * C - X * S}; // mirrored at y = -H/2
                };
                const std::array<std::array<double, 3>, 4> c  = {pt(0, V0), pt(1, V0), pt(0, 1), pt(1, 1)};
                const std::array<std::array<float, 2>, 4>  uv = {{{0, V0}, {1, V0}, {0, 1}, {1, 1}}};
                verts.clear();
                pushQuad(verts, c, uv, f);
                glUniform3f(m_fu.normal, (float)v.n[0], (float)v.n[1], (float)v.n[2]);
                glUniform3f(m_fu.right, (float)v.n[2], 0.F, (float)-v.n[0]);
                glUniform1f(m_fu.seed, v.face->seed);
                glUniform1f(m_fu.angle, (float)v.face->angle);
                bindFace(*v.face);
                glBufferData(GL_ARRAY_BUFFER, verts.size() * sizeof(float), verts.data(), GL_STREAM_DRAW);
                glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
            }
        }

        // ---- 3b. light bursting from the edges (additive, under the opaque faces: only outside the silhouette).
        // One quad per edge, flared away from the cube's center: the quads tile the space around the cube and a
        // fragment only evaluates its own edge (a full-screen pass over all edges cost ~0.5 ms at 720p).
        if (f.rays > 0.0 && f.k > 0.01 && !vis.empty()) {
            auto toPx = [&](const std::array<double, 3>& c) -> std::array<double, 2> {
                const double DEPTH = std::max(-c[2], 1.0);
                return {f.W / 2.0 + f.focal * c[0] / DEPTH, f.H / 2.0 - f.focal * c[1] / DEPTH};
            };
            struct SEdge {
                std::array<double, 2> a, b;
                double                weight;
                float                 hue;
            };
            std::vector<SEdge> edges;
            double             cx = 0, cy = 0;
            int                nc = 0;
            for (const auto& v : vis) {
                const auto TL = toPx(v.corners[0]), TR = toPx(v.corners[1]), BL = toPx(v.corners[2]), BR = toPx(v.corners[3]);
                const std::array<std::array<double, 2>, 4> P = {TL, TR, BL, BR};
                for (const auto& p : P)
                    cx += p[0], cy += p[1], ++nc;
                // left, right (vertical: full strength), top, bottom; a face turned away lends less light
                const std::array<std::pair<int, int>, 4> E = {{{0, 2}, {1, 3}, {0, 1}, {2, 3}}};
                const double FACING = std::clamp(v.n[2], 0.0, 1.0);
                for (int e = 0; e < 4; ++e) {
                    const SEdge NE{P[E[e].first], P[E[e].second], (e < 2 ? 1.0 : 0.5) * (0.45 + 0.55 * FACING), v.face->seed + (float)e * 0.27F};
                    // the shared seam of two faces only once (the brighter one)
                    bool dup = false;
                    for (auto& o : edges) {
                        const double D1 = std::hypot(o.a[0] - NE.a[0], o.a[1] - NE.a[1]) + std::hypot(o.b[0] - NE.b[0], o.b[1] - NE.b[1]);
                        const double D2 = std::hypot(o.a[0] - NE.b[0], o.a[1] - NE.b[1]) + std::hypot(o.b[0] - NE.a[0], o.b[1] - NE.a[1]);
                        if (std::min(D1, D2) < 3.0) {
                            o.weight = std::max(o.weight, NE.weight) * 1.15;
                            dup      = true;
                            break;
                        }
                    }
                    if (!dup)
                        edges.push_back(NE);
                }
            }
            cx /= std::max(nc, 1), cy /= std::max(nc, 1);
            glEnable(GL_BLEND);
            glBlendFuncSeparate(GL_ONE, GL_ONE_MINUS_SRC_ALPHA, GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
            glUseProgram(m_raysProg);
            glUniform2f(m_ru.res, (float)f.W, (float)f.H);
            glUniform2f(m_ru.center, (float)cx, (float)cy);
            glUniform1f(m_ru.k, (float)f.k);
            glUniform1f(m_ru.rays, (float)f.rays);
            glUniform1f(m_ru.mix, (float)f.raysMix);
            glUniform1f(m_ru.ambient, (float)std::clamp(f.raysAmbient, 0.0, 2.0));
            glUniform1f(m_ru.time, (float)f.time);
            glUniform1f(m_ru.spin, (float)f.spin);
            glUniform1f(m_ru.scale, (float)std::clamp(f.scale, 0.25, 8.0));
            glUniform1i(m_ru.scanAxis, std::abs(f.pxToClip[1]) > std::abs(f.pxToClip[4]) ? 1 : 0);
            setRainbow(m_ru.rainbow, m_ru.rainbowN);
            const double REACH = f.H * 0.75;
            const auto&  M     = f.pxToClip;
            auto         vert  = [&](std::vector<float>& out, double x, double y) {
                out.insert(out.end(), {(float)(M[0] * x + M[1] * y + M[2]), (float)(M[3] * x + M[4] * y + M[5]), 0.F, (float)(M[6] * x + M[7] * y + M[8]),
                                                (float)(x / f.W), (float)(y / f.H), 0.F, 0.F, 0.F});
            };
            for (const auto& e : edges) {
                auto out = [&](const std::array<double, 2>& p) -> std::array<double, 2> {
                    double dx = p[0] - cx, dy = p[1] - cy;
                    const double L = std::max(std::hypot(dx, dy), 1e-3);
                    return {p[0] + dx / L * REACH, p[1] + dy / L * REACH};
                };
                const auto A2 = out(e.a), B2 = out(e.b);
                verts.clear();
                vert(verts, e.a[0], e.a[1]);
                vert(verts, e.b[0], e.b[1]);
                vert(verts, A2[0], A2[1]);
                vert(verts, B2[0], B2[1]);
                glUniform4f(m_ru.seg, (float)e.a[0], (float)e.a[1], (float)e.b[0], (float)e.b[1]);
                glUniform2f(m_ru.info, (float)e.weight, e.hue);
                glBufferData(GL_ARRAY_BUFFER, verts.size() * sizeof(float), verts.data(), GL_STREAM_DRAW);
                glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
            }
            // back to the face program for the faces and halos
            glUseProgram(m_faceProg);
        }

        // ---- 4. faces, far to near (opaque)
        glDisable(GL_BLEND);
        glUniform1i(m_fu.pass, 0);
        for (const auto& v : vis) {
            verts.clear();
            pushQuad(verts, v.corners, UV, f);
            glUniform3f(m_fu.normal, (float)v.n[0], (float)v.n[1], (float)v.n[2]);
                glUniform3f(m_fu.right, (float)v.n[2], 0.F, (float)-v.n[0]);
            glUniform1f(m_fu.seed, v.face->seed);
            glUniform1f(m_fu.angle, (float)v.face->angle);
            bindFace(*v.face);
            glBufferData(GL_ARRAY_BUFFER, verts.size() * sizeof(float), verts.data(), GL_STREAM_DRAW);
            glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
        }

        // ---- 5. halos (additive, outside each face): the glowing silhouette and the bright shared edge
        if (config::glow() > 0.0 && f.k > 0.01) {
            glEnable(GL_BLEND);
            glUniform1i(m_fu.pass, 1);
            const double MPX = f.H * 0.14;
            const double MU = MPX / f.W, MV = MPX / f.H;
            // only the frame around each face is drawn (4 strips): shading the whole expanded quad and
            // discarding its inside cost ~1 ms at 1080p on an Iris Xe
            auto facePoint = [&](const SVis& v, double u, double vv) -> std::array<double, 3> {
                const double PHI = v.face->angle, S = std::sin(PHI), C = std::cos(PHI);
                const double X = (u - 0.5) * f.W;
                return {A * S + X * C, (0.5 - vv) * f.H, CZ + A * C - X * S};
            };
            for (const auto& v : vis) {
                // u/v rectangles in face uv space (top-left origin): left, right, top, bottom strips
                const double R[4][4] = {{-MU, -MV, 0.0, 1.0 + MV}, {1.0, -MV, 1.0 + MU, 1.0 + MV}, {0.0, -MV, 1.0, 0.0}, {0.0, 1.0, 1.0, 1.0 + MV}};
                verts.clear();
                for (const auto& r : R) {
                    const std::array<std::array<double, 3>, 4> c = {facePoint(v, r[0], r[1]), facePoint(v, r[2], r[1]), facePoint(v, r[0], r[3]), facePoint(v, r[2], r[3])};
                    const std::array<std::array<float, 2>, 4>  uv = {{{(float)r[0], (float)r[1]}, {(float)r[2], (float)r[1]}, {(float)r[0], (float)r[3]}, {(float)r[2], (float)r[3]}}};
                    std::vector<float> q;
                    pushQuad(q, c, uv, f);
                    // strip order TL TR BL BR -> two triangles
                    for (int idx : {0, 1, 2, 2, 1, 3})
                        verts.insert(verts.end(), q.begin() + idx * 9, q.begin() + idx * 9 + 9);
                }
                glUniform3f(m_fu.normal, (float)v.n[0], (float)v.n[1], (float)v.n[2]);
                glUniform3f(m_fu.right, (float)v.n[2], 0.F, (float)-v.n[0]);
                glUniform1f(m_fu.seed, v.face->seed);
                glUniform1f(m_fu.angle, (float)v.face->angle);
                glBindTexture(GL_TEXTURE_2D, v.face->tex);
                glBufferData(GL_ARRAY_BUFFER, verts.size() * sizeof(float), verts.data(), GL_STREAM_DRAW);
                glDrawArrays(GL_TRIANGLES, 0, (GLsizei)(verts.size() / 9));
            }
        }
        glBindTexture(GL_TEXTURE_2D, 0);
    }

    // ------------------------------------------------------------------------------------------ timers

    void CCubeRenderer::timerBegin(eTimer which) {
        if (!m_timerOk || m_activeQuery >= 0)
            return;
        for (int i = 0; i < (int)m_queries.size(); ++i) {
            if (!m_queries[i].pending && m_queries[i].id) {
                glBeginQuery(GL_TIME_ELAPSED_EXT, m_queries[i].id);
                m_queries[i].which = which;
                m_activeQuery      = i;
                return;
            }
        }
    }

    void CCubeRenderer::timerEnd(eTimer which) {
        if (!m_timerOk || m_activeQuery < 0)
            return;
        glEndQuery(GL_TIME_ELAPSED_EXT);
        m_queries[m_activeQuery].pending = true;
        m_activeQuery                    = -1;
    }

    void CCubeRenderer::pollTimers() {
        if (!m_timerOk)
            return;
        GLint disjoint = 0;
        glGetIntegerv(GL_GPU_DISJOINT_EXT, &disjoint);
        for (auto& q : m_queries) {
            if (!q.pending)
                continue;
            GLuint avail = 0;
            glGetQueryObjectuiv(q.id, GL_QUERY_RESULT_AVAILABLE, &avail);
            if (!avail)
                continue;
            uint64_t ns = 0;
            if (g_getQueryObjectui64v)
                g_getQueryObjectui64v(q.id, GL_QUERY_RESULT, &ns);
            else {
                GLuint ns32 = 0;
                glGetQueryObjectuiv(q.id, GL_QUERY_RESULT, &ns32);
                ns = ns32;
            }
            q.pending = false;
            if (disjoint)
                continue;
            auto&        s  = m_stats[q.which];
            const double MS = ns / 1e6;
            s.totalMs += MS;
            s.maxMs  = std::max(s.maxMs, MS);
            s.lastMs = MS;
            s.n++;
        }
    }

    std::string CCubeRenderer::statsLine() const {
        if (!m_ready)
            return "gpu timers: GL not set up yet (no transition since the plugin loaded)";
        if (!m_timerOk)
            return "gpu timers: unsupported (no GL_EXT_disjoint_timer_query)";
        const auto& C = m_stats[TIMER_CAPTURE];
        const auto& D = m_stats[TIMER_DRAW];
        return std::format("gpu capture: n={} avg={:.3f}ms max={:.3f}ms | gpu cube draw: n={} avg={:.3f}ms max={:.3f}ms", C.n, C.n ? C.totalMs / C.n : 0.0, C.maxMs, D.n,
                           D.n ? D.totalMs / D.n : 0.0, D.maxMs);
    }

    void CCubeRenderer::resetStats() {
        m_stats = {};
    }

    void CCubeRenderer::dumpFrame(const std::string& dir, int w, int h, GLuint fbo) {
        if (dir.empty() || w <= 0 || h <= 0 || w * (size_t)h > 16u * 1024 * 1024)
            return;
        ::mkdir(dir.c_str(), 0755);
        std::vector<uint8_t> px((size_t)w * h * 4);
        GLint                prevRead = 0;
        glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &prevRead);
        glBindFramebuffer(GL_READ_FRAMEBUFFER, fbo);
        glPixelStorei(GL_PACK_ALIGNMENT, 1);
        glReadPixels(0, 0, w, h, GL_RGBA, GL_UNSIGNED_BYTE, px.data());
        glBindFramebuffer(GL_READ_FRAMEBUFFER, (GLuint)prevRead);
        const auto PATH = std::format("{}/frame-{:05d}.ppm", dir, m_dumpIndex++);
        FILE*      fp   = std::fopen(PATH.c_str(), "wb");
        if (!fp)
            return;
        std::fprintf(fp, "P6\n%d %d\n255\n", w, h);
        std::vector<uint8_t> row((size_t)w * 3);
        for (int y = 0; y < h; ++y) {
            const uint8_t* src = px.data() + (size_t)y * w * 4; // GL row 0 = FB row 0 (Hyprland: logical top)
            for (int x = 0; x < w; ++x) {
                row[x * 3 + 0] = src[x * 4 + 0];
                row[x * 3 + 1] = src[x * 4 + 1];
                row[x * 3 + 2] = src[x * 4 + 2];
            }
            std::fwrite(row.data(), 1, row.size(), fp);
        }
        std::fclose(fp);
    }
}

#pragma GCC visibility pop
