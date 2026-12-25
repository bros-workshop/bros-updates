// GL side of the cube: shader programs, per-frame geometry, cached backdrop, GPU timer queries.
// Everything here runs on Hyprland's EGL context, inside CGLStateGuard.
#pragma once

#include "globals.hpp"
#include "config.hpp"

#include <GLES3/gl32.h>

#include <array>
#include <cstdint>
#include <string>
#include <thread>
#include <vector>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip KF_LOCAL {

    struct SFaceDraw {
        GLuint tex  = 0;
        double angle = 0; // radians, 0 = facing the camera, + = turned to the right (next face side)
        float  seed = 0;
        GLuint before = 0;
        float  beforeMix = 0;
    };

    struct SCubeFrame {
        double                 W = 0, H = 0; // px (logical orientation, m_transformedSize)
        double                 k     = 0;    // presence 0..1
        double                 pullback = 0; // px the camera moved back
        double                 focal = 0;    // px
        double                 spin  = 0;    // faces (for parallax)
        double                 time  = 0;    // s since transition start
        std::vector<SFaceDraw> faces;        // any order; the renderer sorts and culls
        // px -> clip for the current target (Hyprland's projectBoxToTarget(ctx, {0,0,1,1}), row-major 3x3)
        std::array<float, 9>   pxToClip{};
        GLuint                 wallpaperTex = 0; // for backdrop = wallpaper
        int                    monitorId    = -1;
        int                    ringN        = 0; // >= 2: faces sit on a true N-sided prism (inradius from the face width)
        double                 holo         = 0; // holographic foil strength
        double                 rays         = 0; // light bursting from the edges
        double                 raysMix      = 0.6;
        double                 raysAmbient  = 0;  // 0..1: held still, the light drifts
        double                 scale        = 1; // output scale: neon line width and scanline pitch (logical px)
    };

    class CCubeRenderer {
      public:
        ~CCubeRenderer();

        void prepare();              // build the programs on another thread; GL context must be current
        bool init(std::string& err); // GL context must be current
        void destroy();              // GL context must be current
        bool ready() const {
            return m_ready;
        }

        // draws the whole cube into the currently bound framebuffer (Hyprland's work buffer), full viewport
        void draw(const SCubeFrame& f);

        // backdrop cache: regenerated when size/mode/palette changed, freed by dropBackdrop()
        void dropBackdrop();
        bool hasBackdrop() const {
            return m_bdTex != 0;
        }

        // ---- GPU timing (GL_EXT_disjoint_timer_query); no-ops if unsupported
        enum eTimer : uint8_t {
            TIMER_CAPTURE = 0,
            TIMER_DRAW    = 1,
        };
        void        timerBegin(eTimer which);
        void        timerEnd(eTimer which);
        void        pollTimers();
        std::string statsLine() const;
        void        resetStats();
        bool        timersSupported() const {
            return m_timerOk;
        }

        // debug: dump the current read framebuffer region (W x H) to dir/frame-%05d.ppm
        void dumpFrame(const std::string& dir, int w, int h, GLuint fbo);

      private:
        bool   m_ready = false;
        std::jthread          m_worker;
        std::array<GLuint, 4> m_prepared{}; // the worker's, until it is joined
        void                  finishPrepare();
        GLuint m_faceProg = 0, m_bdProg = 0, m_blitProg = 0, m_raysProg = 0;
        GLuint m_vao = 0, m_vbo = 0;

        struct {
            GLint tex, pass, normal, k, shade, shine, glow, reflect, facePx, time, seed, rainbow, rainbowN, angle, scale, scanAxis, holo, right, before, beforeMix;
        } m_fu{};
        struct {
            GLint res, seg, info, center, k, rays, mix, time, spin, scale, scanAxis, rainbow, rainbowN, ambient;
        } m_ru{};
        struct {
            GLint mode, res, time, spin, k, bg, c1, c2, rainbow, rainbowN, tex;
        } m_bu{};
        struct {
            GLint tex, offset, scale;
        } m_blu{};

        // cached backdrop (rendered once per size/mode/palette)
        GLuint      m_bdFbo = 0, m_bdTex = 0;
        int         m_bdW = 0, m_bdH = 0;
        std::string m_bdKey;
        bool        renderBackdropCache(const SCubeFrame& f, int mode);

        // timers
        bool m_timerOk = false;
        struct SQuery {
            GLuint id      = 0;
            bool   pending = false;
            eTimer which   = TIMER_DRAW;
        };
        std::array<SQuery, 16> m_queries{};
        int                    m_activeQuery = -1;
        struct SStat {
            double   totalMs = 0, maxMs = 0, lastMs = 0;
            uint64_t n       = 0;
        };
        std::array<SStat, 2> m_stats{};

        int                  m_dumpIndex = 0;

        void                 pushQuad(std::vector<float>& v, const std::array<std::array<double, 3>, 4>& cam, const std::array<std::array<float, 2>, 4>& uv,
                                      const SCubeFrame& f) const;
    };
}

#pragma GCC visibility pop
