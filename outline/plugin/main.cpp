// outline/plugin/main.cpp — BrOS Outline: tells the mouse effects what the cursor really looks like.
//
// Hyprland knows the cursor's image, hotspot and whether it is shown; a layer-shell client (cursor-fluid) does
// not. This plugin listens to the pointer manager's "cursor changed" signal and publishes the current shape to
//   $XDG_RUNTIME_DIR/hyprbro/cursor-shape.<instance signature>
// (written to a temp file and renamed, so a reader never sees half a record). Format: outline/FORMAT.md.
// It also draws the part of an effect that belongs in front of the cursor (class Front below). It hooks no functions.
#include <hyprland/src/Compositor.hpp>
#include <hyprland/src/config/ConfigValue.hpp>
#include <hyprland/src/desktop/state/WindowState.hpp>
#include <hyprland/src/desktop/view/WLSurface.hpp>
#include <hyprland/src/desktop/view/LayerSurface.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>
#include <hyprland/src/desktop/view/window/WindowPresentation.hpp>
#include <hyprland/src/event/EventBus.hpp>
#include <hyprland/src/managers/SessionLockManager.hpp>
#include <hyprland/src/managers/eventLoop/EventLoopManager.hpp>
#include <hyprland/src/managers/fullscreen/FullscreenController.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/plugins/PluginAPI.hpp>
#include <hyprland/src/pointer/PointerManager.hpp>
#include <hyprland/src/protocols/core/Compositor.hpp>
#include <hyprland/src/protocols/core/Seat.hpp>
#include <hyprland/src/protocols/core/Subcompositor.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/state/MonitorState.hpp>
#include <hyprland/src/render/Texture.hpp>
#include <hyprland/src/render/pass/PassElement.hpp>
#include <hyprland/src/render/pass/TexPassElement.hpp>

#include "safety.hpp"

#include <GLES3/gl32.h>
#include <drm_fourcc.h>

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <cmath>
#include <map>
#include <memory>
#include <string>
#include <string_view>
#include <sys/stat.h>

#include "../pass/pass_glsl.h"
#include <unistd.h>
#include <vector>

#pragma GCC visibility push(hidden)

namespace {
    constexpr uint32_t FLAG_VISIBLE = 1;  // a cursor is shown
    constexpr uint32_t FLAG_PIXELS  = 2;  // w*h RGBA pixels follow (else only the logical size is known)
    constexpr uint32_t FLAG_SUBSURFACE = 4;  // Front can read the child buffer and refresh xray blur
    constexpr uint32_t FLAG_BLUR_PACING = 8; // Front can pace cached blur independently of the child
    constexpr uint32_t FLAG_FINE = 16;  // the pass reads offsets of 12 bits an axis
    constexpr int      MAX_SIDE     = 256;
    constexpr int      BENT_SIDE    = 1024;  // a floppy pointer's picture has room to swing in; what is drawn in it is small
    constexpr auto     BENT_EVERY   = std::chrono::milliseconds(40);  // ... and changes at every frame

    struct Header {
        char     magic[8];  // "BROSCUR1"
        uint32_t serial;    // goes up with every published change
        uint32_t flags;
        uint32_t w, h;      // image size, pixels (0 without FLAG_PIXELS)
        float    hotX, hotY;        // hotspot, logical px from the image's top-left
        float    scale;             // image pixels per logical px
        float    logicalW, logicalH;
    };
    static_assert(sizeof(Header) == 44);

    class Feed {
      public:
        bool start() {
            const char* rt = getenv("XDG_RUNTIME_DIR");
            if (!rt || !*rt || !g_pCompositor || g_pCompositor->m_instanceSignature.empty() || !Pointer::mgr())
                return false;
            m_dir = std::string(rt) + "/hyprbro";
            mkdir(m_dir.c_str(), 0700);
            m_path = m_dir + "/cursor-shape." + g_pCompositor->m_instanceSignature;
            m_listener = Pointer::mgr()->m_events.cursorChanged.listen([this] { changed(); });
            publish();
            return true;
        }

        ~Feed() {
            m_listener.reset();
            if (m_later && g_pEventLoopManager)
                g_pEventLoopManager->removeTimer(m_later);
            if (!m_path.empty())
                unlink(m_path.c_str());
        }

        void enableSubsurface() {
            m_subsurface = true;
            publish();
        }

      private:
        // Halfpipe marks the picture of a floppy pointer.
        static bool bent(const auto& img) {
            if constexpr (requires { img.oneFrame; })
                return img.oneFrame;
            else
                return false;
        }

        // A bending pointer is told a few times a second, and once more when it has come to rest.
        void changed() {
            const auto wait = m_told + BENT_EVERY - std::chrono::steady_clock::now();
            if (!bent(Pointer::mgr()->currentCursorImage()) || wait <= wait.zero()) {
                publish();
                return;
            }
            if (m_waiting || !g_pEventLoopManager)
                return;
            if (!m_later) {
                m_later = makeShared<CEventLoopTimer>(std::nullopt, [this](SP<CEventLoopTimer>, void*) {
                    m_waiting = false;
                    publish();
                }, nullptr);
                g_pEventLoopManager->addTimer(m_later);
            }
            m_waiting = true;
            m_later->updateTimeout(wait);
        }

        // Only the square around what is drawn. Returns where it starts.
        static Vector2D crop(std::vector<uint8_t>& px, int& w, int& h) {
            int x0 = w, y0 = h, x1 = -1, y1 = -1;
            for (int y = 0; y < h; y++)
                for (int x = 0; x < w; x++)
                    if (px[((size_t)w * y + x) * 4 + 3]) {
                        x0 = std::min(x0, x), x1 = std::max(x1, x);
                        y0 = std::min(y0, y), y1 = std::max(y1, y);
                    }
            if (x1 < 0)
                return {};
            const int side = std::max(x1 - x0, y1 - y0) + 1;
            std::vector<uint8_t> out((size_t)side * side * 4);
            for (int y = y0; y <= y1; y++)
                std::copy_n(px.begin() + ((size_t)w * y + x0) * 4, (size_t)(x1 - x0 + 1) * 4, out.begin() + (size_t)side * (y - y0) * 4);
            px = std::move(out);
            w = h = side;
            return Vector2D(x0, y0);
        }

        // Premultiplied RGBA8, row-major, no padding. Empty = pixels not readable (e.g. a GPU-only client buffer).
        static std::vector<uint8_t> pixels(const Pointer::CPointerManager::SCursorImage& img, int& w, int& h) {
            std::vector<uint8_t> out;
            const uint8_t*       src    = nullptr;
            size_t               stride = 0, avail = 0;
            bool                 swapRB = true;  // ARGB8888 little-endian is B,G,R,A in memory

            if (img.pBuffer) {
                const auto attrs = img.pBuffer->shm();
                if (!attrs.success || attrs.format != DRM_FORMAT_ARGB8888)
                    return out;
                auto [data, fmt, size] = img.pBuffer->beginDataPtr(0);
                (void)fmt;
                (void)size;
                src    = data;
                w      = attrs.size.x;
                h      = attrs.size.y;
                stride = attrs.stride;
                avail  = stride * (size_t)std::max(h, 0);
            } else if (img.surface && img.surface->resource()) {
                const auto res = img.surface->resource();
                if (!res->m_role || res->m_role->role() != SURFACE_ROLE_CURSOR || !res->m_current.texture)
                    return out;
                const auto fmt = res->m_current.texture->m_drmFormat;
                if (fmt == DRM_FORMAT_ABGR8888)
                    swapRB = false;
                else if (fmt && fmt != DRM_FORMAT_ARGB8888)
                    return out;
                auto& data = CCursorSurfaceRole::cursorPixelData(res);
                src        = data.data();
                w          = res->m_current.bufferSize.x;
                h          = res->m_current.bufferSize.y;
                stride     = (size_t)std::max(w, 0) * 4;
                avail      = data.size();
            }

            if (!src || w <= 0 || h <= 0 || w > (bent(img) ? BENT_SIDE : MAX_SIDE) || h > (bent(img) ? BENT_SIDE : MAX_SIDE) || stride < (size_t)w * 4 || avail < stride * (size_t)(h - 1) + (size_t)w * 4)
                return out;

            out.resize((size_t)w * h * 4);
            for (int y = 0; y < h; y++) {
                const uint8_t* s = src + stride * y;
                uint8_t*       d = out.data() + (size_t)w * 4 * y;
                for (int x = 0; x < w; x++, s += 4, d += 4) {
                    d[0] = swapRB ? s[2] : s[0];
                    d[1] = s[1];
                    d[2] = swapRB ? s[0] : s[2];
                    d[3] = s[3];
                }
            }
            if (img.pBuffer)
                img.pBuffer->endDataPtr();
            return out;
        }

        // An animated cursor commits a new image every frame of its animation. Effects care about the silhouette,
        // so a record is only republished when the alpha mask, the geometry or the visibility changes.
        static uint64_t fingerprint(const Header& hd, const std::vector<uint8_t>& px) {
            uint64_t   hash = 1469598103934665603ULL;
            const auto mix  = [&hash](const void* p, size_t n) {
                const auto* b = static_cast<const uint8_t*>(p);
                for (size_t i = 0; i < n; i++)
                    hash = (hash ^ b[i]) * 1099511628211ULL;
            };
            mix(&hd.flags, sizeof hd.flags);
            mix(&hd.w, sizeof(uint32_t) * 2 + sizeof(float) * 5);
            for (size_t i = 3; i < px.size(); i += 4) {
                const uint8_t a = px[i] >> 4;  // ignore shimmer in soft edges
                hash            = (hash ^ a) * 1099511628211ULL;
            }
            return hash;
        }

        void publish() {
            m_told = std::chrono::steady_clock::now();
            try {
                const auto& img = Pointer::mgr()->currentCursorImage();
                Header      hd{};
                memcpy(hd.magic, "BROSCUR1", 8);
                std::vector<uint8_t> px;
                if (img.pBuffer || img.surface) {
                    hd.flags |= FLAG_VISIBLE;
                    int w = 0, h = 0;
                    px                  = pixels(img, w, h);
                    const auto logical  = img.logicalSize();
                    hd.hotX             = img.hotspot.x;
                    hd.hotY             = img.hotspot.y;
                    hd.scale            = img.scale > 0 ? img.scale : 1.F;
                    hd.logicalW         = logical.x;
                    hd.logicalH         = logical.y;
                    if (!px.empty() && bent(img)) {
                        const auto from = crop(px, w, h) / hd.scale;
                        hd.hotX -= from.x;
                        hd.hotY -= from.y;
                        hd.logicalW = w / hd.scale;
                        hd.logicalH = h / hd.scale;
                        if (w > MAX_SIDE)
                            px.clear();
                    }
                    if (!px.empty()) {
                        hd.flags |= FLAG_PIXELS;
                        hd.w = w;
                        hd.h = h;
                    }
                }
                hd.flags |= FLAG_FINE;
                if (m_subsurface)
                    hd.flags |= FLAG_SUBSURFACE | FLAG_BLUR_PACING;
                const uint64_t fp = fingerprint(hd, px);
                if (m_written && fp == m_last)
                    return;
                hd.serial = ++m_serial;

                const std::string tmp = m_path + ".tmp";
                const int         fd  = open(tmp.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC | O_NOFOLLOW, 0600);
                if (fd < 0)
                    return;
                bool ok = write(fd, &hd, sizeof hd) == (ssize_t)sizeof hd;
                if (ok && !px.empty())
                    ok = write(fd, px.data(), px.size()) == (ssize_t)px.size();
                close(fd);
                if (ok && rename(tmp.c_str(), m_path.c_str()) == 0) {
                    m_last    = fp;
                    m_written = true;
                } else
                    unlink(tmp.c_str());
            } catch (...) {
                // Never let a cursor change take the compositor down.
                std::fputs("hypr-outline: cursor feed guard caught an exception\n", stderr);
            }
        }

        std::string         m_dir, m_path;
        CHyprSignalListener m_listener;
        uint64_t            m_last    = 0;
        uint32_t            m_serial  = 0;
        bool                m_written = false;
        bool                m_subsurface = false;
        SP<CEventLoopTimer> m_later;   // the change that came too soon after the last one
        bool                m_waiting = false;
        std::chrono::steady_clock::time_point m_told;
    };

    // Flames in front of the cursor. A layer surface cannot draw above the cursor, so cursor-fluid carries the
    // part of an effect that belongs in front in the upper half of a double-height buffer and shows Hyprland only
    // the lower half (fluid/effects/slot.c). When such a buffer is on screen this draws the upper half right
    // after the cursor, and keeps that monitor on a software cursor: a hardware cursor plane is above everything.
    constexpr float REACH_MAX = 576.F;  // logical px: the farthest from the pointer an effect may ask to touch (FX_REACH_MAX)

    constexpr float DISTORT_MAX = 24.F;  // logical px at full red/green (FX_DISTORT_MAX in fluid/effects/fx.h)

    // Heat distortion: bends what has been drawn so far (wallpaper and the layers under the windows) by the
    // offsets in the top strip of cursor-fluid's buffer. Copies the area around the pointer out of the
    // framebuffer being drawn and draws it back displaced. Own GL program; every piece of GL state it touches is
    // put back.
    // What the effect says about its pass (fluid/effects/fx.h, struct fx_pass), read from
    // $XDG_RUNTIME_DIR/hyprbro/fx-pass.<signature> when that file changes.
    // The largest accepted offset and split, plus the aligned block's sampling footprint.
    constexpr float PASS_BLEED_MAX = 2 * 512.F + 16.F;

    struct PassInfo {
        float reach = 512, redraw = 0, bleed = -1;
        float offsetSmooth = DISTORT_MAX, offsetHard = 64, splitSmooth = 16, splitHard = 64;
        bool  blurHold = false;
        int   blurQuietMs = 350;
        int   blurFPS = 0;  // 0: refresh on each relevant child commit
        int   blurIdleFPS = 0;
        bool  stale = false;
        float fine  = 0;  // 0, or 1 + who: offsets of 12 bits an axis (fx.h, fx_pass.fine)
        float ramp[15] = {}, add[9] = {};
    };

    class Distorter {
      public:
        ~Distorter() {
            // The GL context may be gone or not current at unload: leave the objects to the context.
        }

        // No heat on this monitor this frame: let its copies go (called while rendering, so the context is current).
        // The next appearance starts from a fresh whole frame.
        void rest(uint64_t monitor) {
            for (const uint64_t key : {monitor * 2, monitor * 2 + 1}) {
                const auto it = m_copies.find(key);
                if (it == m_copies.end())
                    continue;
                glDeleteFramebuffers(1, &it->second.fb);
                glDeleteTextures(1, &it->second.tex);
                if (it->second.prev.tex) {
                    glDeleteFramebuffers(1, &it->second.prev.fb);
                    glDeleteTextures(1, &it->second.prev.tex);
                }
                m_copies.erase(it);
            }
        }

        // top = false: before the windows, weighted by 1 - min(1, 2 blue). top = true: over everything drawn so far,
        // weighted by min(1, 2 blue). An effect chooses per pixel how much of its heat bends only the desktop and how much bends all.
        // cursorPx: where the software cursor was drawn (framebuffer px), with its texture; the top pass leaves it
        // alone unless the map's blue is above 0.5 (0.5 = everything but the cursor, 1 = the cursor too).
        //
        // Damage. The pass reads the pixels around every pixel it writes, so it must never read its own output.
        // With partial damage the framebuffer outside the damaged rectangles still holds last frame's finished,
        // already-bent picture. So the pass keeps its own copy of the frame as it was BEFORE bending (one per
        // monitor and stage), refreshes that copy only inside this frame's damage, and writes only inside the
        // damage. Nothing outside what Hyprland redraws anyway is touched. The copy is primed by one whole frame
        // when the effect appears.
        // strips: how many monitor-sized strips the effect's buffer holds (3 = distortion only, 4 = glitch too).
        void draw(Render::CRenderContext& ctx, const SP<Render::ITexture>& map, const CBox& areaPx, float scale, bool top, int strips, const PassInfo& pass,
                  const SP<Render::ITexture>& cursor = nullptr, const CBox& cursorPx = {}) {
            if (m_broken || !map || !map->m_texID || areaPx.w < 2 || areaPx.h < 2)
                return;
            const auto mon = ctx.m_data.pMonitor.lock();
            if (!mon)
                return;
            const bool external = map->m_type == Render::TEXTURE_EXTERNAL;
            const bool glitch   = strips >= 4;
            GLuint&    prog     = m_programs[external][glitch];
            if (!prog && !(prog = build(external, glitch))) {
                m_broken = true;
                return;
            }

            GLint vp[4], drawFB, readFB, program, vao, arrayBuf, activeTex, tex0, tex1, tex3, texExt1 = 0, scissorBox[4];
            glGetIntegerv(GL_VIEWPORT, vp);
            if (vp[2] < 2 || vp[3] < 2 || vp[2] > 16384 || vp[3] > 16384)
                return;
            glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &drawFB);
            glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &readFB);
            glGetIntegerv(GL_CURRENT_PROGRAM, &program);
            glGetIntegerv(GL_VERTEX_ARRAY_BINDING, &vao);
            glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &arrayBuf);
            glGetIntegerv(GL_ACTIVE_TEXTURE, &activeTex);
            glActiveTexture(GL_TEXTURE0);
            glGetIntegerv(GL_TEXTURE_BINDING_2D, &tex0);
            glActiveTexture(GL_TEXTURE3);
            glGetIntegerv(GL_TEXTURE_BINDING_2D, &tex3);
            glActiveTexture(GL_TEXTURE1);
            glGetIntegerv(GL_TEXTURE_BINDING_2D, &tex1);
            if (external)
                glGetIntegerv(GL_TEXTURE_BINDING_EXTERNAL_OES, &texExt1);
            const GLboolean blend = glIsEnabled(GL_BLEND), scissor = glIsEnabled(GL_SCISSOR_TEST);
            glGetIntegerv(GL_SCISSOR_BOX, scissorBox);

            // framebuffer px (top-left origin) -> clip, exactly as Hyprland projects its own boxes onto this target
            const auto M  = g_pHyprRenderer->projectBoxToTarget(ctx, CBox{0, 0, 1, 1}).getMatrix();
            const auto to = [&](double x, double y) {  // -> window px
                const double cx = M[0] * x + M[1] * y + M[2], cy = M[3] * x + M[4] * y + M[5];
                return Vector2D{(cx * 0.5 + 0.5) * vp[2] + vp[0], (cy * 0.5 + 0.5) * vp[3] + vp[1]};
            };
            struct Rect {
                int x0, y0, x1, y1;
                bool ok() const { return x1 - x0 >= 1 && y1 - y0 >= 1; }
            };
            const auto win = [&](double x, double y, double w, double h) {  // a framebuffer box as a window rectangle
                const Vector2D c[4] = {to(x, y), to(x + w, y), to(x, y + h), to(x + w, y + h)};
                // 0.01 of slack: a whole-pixel edge that lands a hair off must not grow the box by a pixel of
                // stale, already-bent picture
                return Rect{std::max<int>(vp[0], std::floor(std::min({c[0].x, c[1].x, c[2].x, c[3].x}) + 0.01)),
                            std::max<int>(vp[1], std::floor(std::min({c[0].y, c[1].y, c[2].y, c[3].y}) + 0.01)),
                            std::min<int>(vp[0] + vp[2], std::ceil(std::max({c[0].x, c[1].x, c[2].x, c[3].x}) - 0.01)),
                            std::min<int>(vp[1] + vp[3], std::ceil(std::max({c[0].y, c[1].y, c[2].y, c[3].y}) - 0.01))};
            };

            if (!m_vao) {
                glGenVertexArrays(1, &m_vao);
                glGenBuffers(1, &m_vbo);
            }
            auto& copy = m_copies[(uint64_t)mon->m_id * 2 + (top ? 1 : 0)];
            glActiveTexture(GL_TEXTURE0);
            if (!copy.tex) {
                glGenTextures(1, &copy.tex);
                glGenFramebuffers(1, &copy.fb);
            }
            glBindTexture(GL_TEXTURE_2D, copy.tex);
            if (vp[2] != copy.w || vp[3] != copy.h) {
                glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, vp[2], vp[3], 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
                glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
                glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
                glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
                glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
                glBindFramebuffer(GL_DRAW_FRAMEBUFFER, copy.fb);
                glFramebufferTexture2D(GL_DRAW_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, copy.tex, 0);
                copy.w      = vp[2];
                copy.h      = vp[3];
                copy.primed = false;
            }

            // this frame's damage, in framebuffer px
            const CBox whole{0, 0, mon->m_transformedSize.x, mon->m_transformedSize.y};
            auto       damaged = ctx.m_data.damage.copy().intersect(whole);
            const auto extents = damaged.getExtents();
            const bool all     = !damaged.empty() && damaged.getRects().size() == 1 && extents.x <= 0 && extents.y <= 0 && extents.w >= whole.w && extents.h >= whole.h;
            if (all)
                copy.primed = true;

            // refresh the unbent copy inside the damage
            glDisable(GL_SCISSOR_TEST);
            glBindFramebuffer(GL_READ_FRAMEBUFFER, drawFB);
            glBindFramebuffer(GL_DRAW_FRAMEBUFFER, copy.fb);
            for (const auto& r : damaged.getRects()) {
                const auto w = win(r.x1, r.y1, r.x2 - r.x1, r.y2 - r.y1);
                if (w.ok())
                    glBlitFramebuffer(w.x0, w.y0, w.x1, w.y1, w.x0 - vp[0], w.y0 - vp[1], w.x1 - vp[0], w.y1 - vp[1], GL_COLOR_BUFFER_BIT, GL_NEAREST);
            }
            glBindFramebuffer(GL_DRAW_FRAMEBUFFER, drawFB);
            glBindFramebuffer(GL_READ_FRAMEBUFFER, readFB);

            const auto restore = [&] {
                glBindVertexArray(vao);
                glBindBuffer(GL_ARRAY_BUFFER, arrayBuf);
                glActiveTexture(GL_TEXTURE3);
                glBindTexture(GL_TEXTURE_2D, tex3);
                glActiveTexture(GL_TEXTURE1);
                if (external)
                    glBindTexture(GL_TEXTURE_EXTERNAL_OES, texExt1);
                glBindTexture(GL_TEXTURE_2D, tex1);
                glActiveTexture(GL_TEXTURE0);
                glBindTexture(GL_TEXTURE_2D, tex0);
                glActiveTexture(activeTex);
                glUseProgram(program);
                if (blend)
                    glEnable(GL_BLEND);
                else
                    glDisable(GL_BLEND);
                glScissor(scissorBox[0], scissorBox[1], scissorBox[2], scissorBox[3]);
                if (scissor)
                    glEnable(GL_SCISSOR_TEST);
                else
                    glDisable(GL_SCISSOR_TEST);
            };
            if (!copy.primed) {  // not a whole frame yet: ask for one, bend nothing until it comes
                restore();
                g_pHyprRenderer->damageMonitor(mon);
                return;
            }
            const int x0 = vp[0], y0 = vp[1], w = vp[2], h = vp[3];

            // draw it back displaced
            glDisable(GL_BLEND);
            glUseProgram(prog);
            const GLenum target = external ? GL_TEXTURE_EXTERNAL_OES : GL_TEXTURE_2D;
            glActiveTexture(GL_TEXTURE1);
            glBindTexture(target, map->m_texID);
            glUniform1i(glGetUniformLocation(prog, "uCopy"), 0);
            glUniform1i(glGetUniformLocation(prog, "uMap"), 1);
            glUniform2f(glGetUniformLocation(prog, "uOrigin"), x0, y0);
            glUniform2f(glGetUniformLocation(prog, "uSize"), w, h);
            // window px per framebuffer px along the screen's x and y
            glUniform2f(glGetUniformLocation(prog, "uAx"), M[0] * 0.5F * vp[2], M[3] * 0.5F * vp[3]);
            glUniform2f(glGetUniformLocation(prog, "uAy"), M[1] * 0.5F * vp[2], M[4] * 0.5F * vp[3]);
            glUniform4f(glGetUniformLocation(prog, "uRange"), pass.offsetSmooth * scale, pass.offsetHard * scale, pass.splitSmooth * scale, pass.splitHard * scale);
            glUniform1f(glGetUniformLocation(prog, "uStrips"), strips);
            glUniform1f(glGetUniformLocation(prog, "uFine"), pass.fine);
            glUniform1f(glGetUniformLocation(prog, "uBlock"), std::max(2.F, 16.F * scale));
            glUniform3fv(glGetUniformLocation(prog, "uRamp"), 5, pass.ramp);
            glUniform3fv(glGetUniformLocation(prog, "uAdd"), 3, pass.add);
            glUniform2f(glGetUniformLocation(prog, "uMon"), mon->m_transformedSize.x, mon->m_transformedSize.y);
            // Stale pixels read the pass's own last output: a copy kept per monitor (the top stage only), taken
            // after each pass while the effect asks for it. Until one exists they read the live frame.
            auto&      prev     = m_copies[(uint64_t)mon->m_id * 2 + 1].prev;
            const bool useStale = top && pass.stale && prev.tex && prev.w == vp[2] && prev.h == vp[3] && prev.primed;
            glUniform1f(glGetUniformLocation(prog, "uStale"), useStale ? 1.F : 0.F);
            glUniform1i(glGetUniformLocation(prog, "uPrev"), 3);
            glActiveTexture(GL_TEXTURE3);
            glBindTexture(GL_TEXTURE_2D, useStale ? prev.tex : copy.tex);
            glUniform1f(glGetUniformLocation(prog, "uTop"), top ? 1.F : 0.F);
            const bool spare = top && cursor && cursor->m_texID && cursor->m_type != Render::TEXTURE_EXTERNAL && cursorPx.w >= 1 && cursorPx.h >= 1;
            GLint      tex2  = 0;
            glActiveTexture(GL_TEXTURE2);
            glGetIntegerv(GL_TEXTURE_BINDING_2D, &tex2);
            glUniform1f(glGetUniformLocation(prog, "uCur"), spare ? 1.F : 0.F);
            glUniform1i(glGetUniformLocation(prog, "uCursor"), 2);
            if (spare) {
                glBindTexture(GL_TEXTURE_2D, cursor->m_texID);
                const auto o = to(cursorPx.x, cursorPx.y), u = to(cursorPx.x + cursorPx.w, cursorPx.y), v = to(cursorPx.x, cursorPx.y + cursorPx.h);
                glUniform2f(glGetUniformLocation(prog, "uCurOrigin"), o.x, o.y);
                glUniform2f(glGetUniformLocation(prog, "uCurU"), u.x - o.x, u.y - o.y);
                glUniform2f(glGetUniformLocation(prog, "uCurV"), v.x - o.x, v.y - o.y);
            } else {
                glUniform2f(glGetUniformLocation(prog, "uCurU"), 1, 0);
                glUniform2f(glGetUniformLocation(prog, "uCurV"), 0, 1);
            }
            const float mw = mon->m_transformedSize.x, mh = mon->m_transformedSize.y;
            float       verts[16];
            const double px[4][2] = {{areaPx.x, areaPx.y}, {areaPx.x + areaPx.w, areaPx.y}, {areaPx.x, areaPx.y + areaPx.h}, {areaPx.x + areaPx.w, areaPx.y + areaPx.h}};
            for (int i = 0; i < 4; i++) {
                verts[4 * i]     = M[0] * px[i][0] + M[1] * px[i][1] + M[2];
                verts[4 * i + 1] = M[3] * px[i][0] + M[4] * px[i][1] + M[5];
                verts[4 * i + 2] = px[i][0] / mw;  // the place on the monitor; the shader finds each strip's texel
                verts[4 * i + 3] = px[i][1] / mh;
            }
            glBindVertexArray(m_vao);
            glBindBuffer(GL_ARRAY_BUFFER, m_vbo);
            glBufferData(GL_ARRAY_BUFFER, sizeof verts, verts, GL_STREAM_DRAW);
            glEnableVertexAttribArray(0);
            glVertexAttribPointer(0, 4, GL_FLOAT, GL_FALSE, 0, nullptr);
            // write only inside the damage (and the area)
            glEnable(GL_SCISSOR_TEST);
            for (const auto& r : damaged.copy().intersect(areaPx).getRects()) {
                const auto wr = win(r.x1, r.y1, r.x2 - r.x1, r.y2 - r.y1);
                if (!wr.ok())
                    continue;
                glScissor(wr.x0, wr.y0, wr.x1 - wr.x0, wr.y1 - wr.y0);
                glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
            }

            if (top && pass.stale) {  // keep this output inside the area for the next frame's stale pixels
                if (!prev.tex) {
                    glGenTextures(1, &prev.tex);
                    glGenFramebuffers(1, &prev.fb);
                }
                glActiveTexture(GL_TEXTURE3);
                glBindTexture(GL_TEXTURE_2D, prev.tex);
                const bool fresh = prev.w != vp[2] || prev.h != vp[3];
                if (fresh) {
                    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, vp[2], vp[3], 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
                    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
                    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
                    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
                    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
                    glBindFramebuffer(GL_DRAW_FRAMEBUFFER, prev.fb);
                    glFramebufferTexture2D(GL_DRAW_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, prev.tex, 0);
                    prev.w = vp[2];
                    prev.h = vp[3];
                }
                glDisable(GL_SCISSOR_TEST);
                glBindFramebuffer(GL_READ_FRAMEBUFFER, drawFB);
                glBindFramebuffer(GL_DRAW_FRAMEBUFFER, prev.fb);
                // The first time: the whole screen (what lies outside the area is the finished frame either way).
                const auto keep = fresh || !prev.primed ? Rect{vp[0], vp[1], vp[0] + vp[2], vp[1] + vp[3]} : win(areaPx.x, areaPx.y, areaPx.w, areaPx.h);
                if (keep.ok())
                    glBlitFramebuffer(keep.x0, keep.y0, keep.x1, keep.y1, keep.x0 - vp[0], keep.y0 - vp[1], keep.x1 - vp[0], keep.y1 - vp[1], GL_COLOR_BUFFER_BIT, GL_NEAREST);
                prev.primed = true;
                glBindFramebuffer(GL_DRAW_FRAMEBUFFER, drawFB);
                glBindFramebuffer(GL_READ_FRAMEBUFFER, readFB);
            } else if (top)
                prev.primed = false;

            glActiveTexture(GL_TEXTURE2);
            glBindTexture(GL_TEXTURE_2D, tex2);
            restore();
        }

      private:
        static GLuint compile(GLenum type, const std::string& src) {
            const GLuint sh = glCreateShader(type);
            const char*  p  = src.c_str();
            glShaderSource(sh, 1, &p, nullptr);
            glCompileShader(sh);
            GLint ok = 0;
            glGetShaderiv(sh, GL_COMPILE_STATUS, &ok);
            if (!ok) {
                glDeleteShader(sh);
                return 0;
            }
            return sh;
        }

        static GLuint build(bool external, bool glitch) {
            const std::string vs = "#version 300 es\nlayout(location=0) in vec4 a;\nout vec2 vMap;\n"
                                   "void main(){ gl_Position = vec4(a.xy, 0.0, 1.0); vMap = a.zw; }\n";
            std::string fs = "#version 300 es\n";
            if (external)
                fs += "#extension GL_OES_EGL_image_external_essl3 : require\n";
            if (glitch)
                fs += "#define OUTLINE_PASS_GLITCH 1\n";
            fs += external ? OUTLINE_PASS_FS("samplerExternalOES") : OUTLINE_PASS_FS("sampler2D");
            const GLuint v = compile(GL_VERTEX_SHADER, vs), f = compile(GL_FRAGMENT_SHADER, fs);
            if (!v || !f)
                return 0;
            const GLuint prog = glCreateProgram();
            glAttachShader(prog, v);
            glAttachShader(prog, f);
            glLinkProgram(prog);
            glDeleteShader(v);
            glDeleteShader(f);
            GLint ok = 0;
            glGetProgramiv(prog, GL_LINK_STATUS, &ok);
            if (!ok) {
                glDeleteProgram(prog);
                return 0;
            }
            return prog;
        }

        struct Copy {
            GLuint tex = 0, fb = 0;
            int    w = 0, h = 0;
            bool   primed = false;  // holds a whole unbent frame
            struct {
                GLuint tex = 0, fb = 0;
                int    w = 0, h = 0;
                bool   primed = false;
            } prev;  // the pass's last output, for stale pixels (top stage only)
        };
        std::map<uint64_t, Copy> m_copies;  // monitor id * 2 + stage
        GLuint                   m_programs[2][2] = {}, m_vao = 0, m_vbo = 0;
        bool   m_broken = false;
    };

    class CDistortPassElement : public IPassElement {
      public:
        CDistortPassElement(Distorter* d, SP<Render::ITexture> map, const CBox& areaPx, const CBox& areaLogical, float scale, bool top, int strips,
                            const PassInfo& pass, SP<Render::ITexture> cursor = nullptr, const CBox& cursorPx = {}) :
            m_distorter(d), m_map(std::move(map)), m_areaPx(areaPx), m_areaLogical(areaLogical), m_scale(scale), m_top(top), m_strips(strips), m_pass(pass),
            m_cursor(std::move(cursor)), m_cursorPx(cursorPx) {}
        virtual std::vector<UP<IPassElement>> draw(Render::CRenderContext& ctx) override {
            try {
                m_distorter->draw(ctx, m_map, m_areaPx, m_scale, m_top, m_strips, m_pass, m_cursor, m_cursorPx);
            } catch (...) {
                std::fputs("hypr-outline: distortion render guard caught an exception\n", stderr);
            }
            return {};
        }
        virtual bool                needsLiveBlur(Render::CRenderContext&) override { return false; }
        virtual bool                needsPrecomputeBlur(Render::CRenderContext&) override { return false; }
        virtual std::optional<CBox> boundingBox(Render::CRenderContext&) override { return m_areaLogical; }
        // Every frame must reach the pass whole, hidden parts too: it reads up to DISTORT_MAX px around what it
        // writes, and its copy has to follow every change on the monitor. This costs overdraw inside the damage only.
        virtual bool                disableSimplification(Render::CRenderContext&) override { return true; }
        virtual const char*         passName() override { return "CDistortPassElement"; }
        virtual ePassElementType    type() override { return EK_CUSTOM; }

      private:
        Distorter*           m_distorter;
        SP<Render::ITexture> m_map;
        CBox                 m_areaPx, m_areaLogical;
        float                m_scale;
        bool                 m_top;
        int                  m_strips;
        PassInfo             m_pass;
        SP<Render::ITexture> m_cursor;
        CBox                 m_cursorPx;
    };

    class Front {
      public:
        bool start() {
            m_opened = Event::bus()->m_events.layer.opened.listen([this](PHLLS ls) { guard([&] { track(ls); }); });
            m_closed = Event::bus()->m_events.layer.closed.listen([this](PHLLS ls) { guard([&] { untrack(ls); }); });
            // Moments for the effects' accents (pulse(), below).
            m_button = Event::bus()->m_events.input.mouse.button.listen([this](const IPointer::SButtonEvent& e, Event::SCallbackInfo&) {
                if (e.state == WL_POINTER_BUTTON_STATE_PRESSED)
                    guard([&] { pulse(0, 0.05); });
            });
            m_motion = Event::bus()->m_events.input.mouse.move.listen([this](const Vector2D& pos, Event::SCallbackInfo&) {
                guard([&] {
                    bool released = false;
                    for (auto& [id, update] : m_blur) {
                        if (const auto mon = update.monitor.lock(); mon && update.pointer && !update.pending.empty() &&
                            !mon->logicalBox().containsPoint(pos)) {
                            update.release |= BLUR_POINTER_EXIT;
                            update.due = Time::steadyNow();
                            released = true;
                        }
                    }
                    if (released)
                        armBlurTimer();
                });
            });
            m_key = Event::bus()->m_events.input.keyboard.key.listen([this](const IKeyboard::SKeyEvent& e, Event::SCallbackInfo&) {
                if (e.state == WL_KEYBOARD_KEY_STATE_PRESSED)
                    guard([&] { pulse(1, 0.25); });
            });
            m_window = Event::bus()->m_events.window.open.listen([this](PHLWINDOW) { guard([&] { pulse(2, 0.0); }); });
            m_stage  = Event::bus()->m_events.render.stage.listen([this](const Event::SRenderStageEvent& e) {
                if (e.stage == RENDER_PRE && e.monitor)
                    guard([&] {
                        widen(e.monitor);
                        observeBlur(e.monitor, false);
                    });
                else if (e.stage == RENDER_POST && e.monitor)
                    guard([&] { observeBlur(e.monitor, true); });
                else if ((e.stage == RENDER_LAST_MOMENT || e.stage == RENDER_PRE_WINDOWS) && e.context && e.monitor)
                    guard([&] { draw(e.monitor, e.context->get(), e.stage == RENDER_PRE_WINDOWS); });
            });
            for (const auto& mon : State::monitorState()->monitors()) {
                if (!mon)
                    continue;
                for (const auto& level : mon->m_layerSurfaceLayers)
                    for (const auto& ls : level)
                        if (const auto strong = ls.lock())
                            track(strong);
            }
            return true;
        }

        ~Front() {
            m_opened.reset();
            m_closed.reset();
            m_stage.reset();
            m_motion.reset();
            guard([&] {
                for (auto& [id, update] : m_blur) {
                    if (const auto mon = update.monitor.lock(); mon && !update.pending.empty()) {
                        if (m_traceBlur)
                            std::fprintf(stderr, "outline blur request output=%s via=unload reasons=surface-removed\n", mon->m_name.c_str());
                        mon->m_blurFBDirty = true;
                        mon->addDamage(CBox{update.pending.getExtents().pos(), {1, 1}});
                    }
                }
                HyprlandAPI::invokeHyprctlCommand("pacerpreblur", "forget");
            });
            if (m_blurTimer && g_pEventLoopManager)
                g_pEventLoopManager->removeTimer(m_blurTimer);
            m_tracked.clear();
            for (const auto& mon : m_locked)
                if (const auto strong = mon.lock())
                    Pointer::mgr()->unlockSoftwareForMonitor(strong);
        }

      private:
        enum BlurReason : unsigned {
            BLUR_IDLE_ENTRY = 1 << 0,
            BLUR_WAKE = 1 << 1,
            BLUR_CONSUMER = 1 << 2,
            BLUR_POINTER_EXIT = 1 << 3,
            BLUR_SURFACE_REMOVED = 1 << 4,
        };

        enum class BlurTrigger { Commit, Render, Timer };

        struct BlurUpdate {
            PHLMONITORREF monitor;
            PHLLSREF layer;
            CRegion pending;
            std::vector<CBox> consumers;
            std::optional<Vector2D> pointer;
            Time::steady_tp lastMotion;
            unsigned release = 0;
            bool idleFrozen = false;  // the current held idle has already reached the cache
            Time::steady_tp lastRequest;
            std::optional<Time::steady_tp> due;
            bool requested = false, rebuilding = false;
        };

        struct Tracked {
            struct Damage {
                WP<CWLCallbackResource> frame;
                CRegion pixels;
            };

            PHLLSREF            layer;
            WP<CWLSurfaceResource> child;
            CHyprSignalListener commit, newChild, childQueued, childCommit, childDestroy;
            std::vector<Damage> damage;
            CBox previousReach;
            // Native-size three-strip clients report all nonneutral offsets, including the old
            // frame. Keep this independent of the pointer, which can move before presentation.
            CBox heatBounds, frontBounds;
            Vector2D stripSize;
        };

        template <typename F>
        void guard(F&& f) {
            if (m_dead)
                return;
            try {
                f();
            } catch (...) {
                m_dead = true;  // stop drawing; the effect stays behind the cursor
                std::fputs("hypr-outline: front render guard caught an exception\n", stderr);
            }
        }

        // How many strips the buffer has (fluid/effects/slot.c): 1 = a plain frame, 2 = a front strip on top of
        // it, 3 = distortion, front, frame. 0 = no usable texture.
        static int strips(const Tracked& t, const PHLLS& ls, const PHLMONITOR& mon, SP<Render::ITexture>& tex) {
            if (!ls || !mon || !ls->mapped() || !ls->resource())
                return 0;
            const auto child = t.child.lock();
            tex = child && child->m_mapped ? child->m_current.texture : ls->resource()->m_current.texture;
            if (!tex)
                return 0;
            const auto want = mon->m_transformedSize;
            if (want.y < 1 || std::abs(tex->m_size.x - want.x) > 1)
                return 0;
            for (int n = 1; n <= 4; n++)
                if (std::abs(tex->m_size.y - n * want.y) <= n)
                    return n;
            return 0;
        }

        auto tracked(const PHLLS& ls) {
            return std::ranges::find_if(m_tracked, [&](const auto& t) { return ls && t.layer.lock() == ls; }); // a layer that is gone is nobody's
        }

        void trackChild(const PHLLS& ls, const SP<CWLSubsurfaceResource>& sub) {
            const auto it = tracked(ls);
            if (it == m_tracked.end() || it->child || !sub || sub->m_position != Vector2D{})
                return;
            const auto child = sub->m_surface.lock();
            if (!child)
                return;
            const PHLLSREF weak = ls;
            it->child = child;
            // Hyprland consumes buffer damage before emitting commit. Save the submitted rectangles,
            // keyed by the frame callback so a queued commit cannot pick up a later commit's damage.
            it->childQueued = child->m_events.stateCommit.listen([this, weak](WP<SSurfaceState> state) {
                guard([&] {
                    if (!state || state->callbacks.size() != 1)
                        return;
                    const auto t = tracked(weak.lock());
                    if (t == m_tracked.end())
                        return;
                    std::erase_if(t->damage, [](const auto& d) { return d.frame.expired(); });
                    t->damage.push_back({state->callbacks.front(), state->bufferDamage.copy()});
                });
            });
            it->childCommit = child->m_events.commit.listen([this, weak] { guard([&] { committed(weak.lock(), true); }); });
            it->childDestroy = sub->m_events.destroy.listen([this, weak] {
                guard([&] {
                    const auto ls = weak.lock();
                    if (const auto t = tracked(ls); t != m_tracked.end()) {
                        if (const auto mon = ls->m_monitor.lock())
                            refreshBlur(ls, mon, CRegion{CBox{{}, mon->m_transformedSize}}, true);
                        t->child.reset();
                        t->childQueued.reset();
                        t->childCommit.reset();
                        t->damage.clear();
                        committed(ls);
                    }
                });
            });
            committed(ls, true);
        }

        void setLocked(const PHLMONITOR& mon, bool lock) {
            const auto it = std::ranges::find_if(m_locked, [&](const auto& m) { return m.lock() == mon; });
            if (lock && it == m_locked.end()) {
                Pointer::mgr()->lockSoftwareForMonitor(mon);
                m_locked.emplace_back(mon);
            } else if (!lock && it != m_locked.end()) {
                Pointer::mgr()->unlockSoftwareForMonitor(mon);
                m_locked.erase(it);
            }
        }

        void track(const PHLLS& ls) {
            if (!ls || ls->m_namespace != "cursor-fluid" || !ls->resource())
                return;
            if (tracked(ls) != m_tracked.end())
                return;
            auto& t  = m_tracked.emplace_back();
            t.layer  = ls;
            t.commit = ls->resource()->m_events.commit.listen([this, weak = PHLLSREF(ls)] { guard([&] { committed(weak.lock()); }); });
            t.newChild = ls->resource()->m_events.newSubsurface.listen([this, weak = PHLLSREF(ls)](SP<CWLSubsurfaceResource> sub) {
                guard([&] { trackChild(weak.lock(), sub); });
            });
            for (const auto& sub : ls->resource()->m_subsurfaces)
                trackChild(ls, sub.lock());
        }

        void untrack(const PHLLS& ls) {
            const auto t = tracked(ls);
            if (ls && t != m_tracked.end()) {
                if (const auto mon = ls->m_monitor.lock()) {
                    if (t->child)
                        refreshBlur(ls, mon, CRegion{CBox{{}, mon->m_transformedSize}}, true);
                    setLocked(mon, false);
                }
            }
            std::erase_if(m_tracked, [&](const auto& t) { return t.layer.expired() || t.layer.lock() == ls; });
        }

        static CRegion stripDamage(const CRegion& reported, const CBox& source, const PHLMONITOR& mon) {
            if (source.w <= 0 || source.h <= 0)
                return {};
            return reported.copy().intersect(source).translate(-source.pos()).scale(mon->m_transformedSize / source.size());
        }

        // Only intersect the visible strip's damage with consumers of cached blur. Live blur samples
        // the current scene, and the pass and front strips never go into the cache.
        static std::vector<CBox> cachedBlurConsumers(const PHLMONITOR& mon) {
            static const CConfigValue<Config::INTEGER> enabled("decoration:blur:enabled"),
                optimized("decoration:blur:new_optimizations"), xray("decoration:blur:xray");
            std::vector<CBox> consumers;
            if (!enabled.good() || !*enabled || !optimized.good() || !*optimized || !xray.good() ||
                g_pHyprRenderer->blurProviderRequiresLiveBlur())
                return consumers;
            for (size_t level = 2; level < mon->m_layerSurfaceLayers.size(); level++) {
                for (const auto& weak : mon->m_layerSurfaceLayers[level]) {
                    const auto bar = weak.lock();
                    if (!bar || !bar->mapped() || bar->isHiddenByFullscreen(mon) || !bar->m_ruleApplicator->blur().valueOrDefault() ||
                        !bar->m_ruleApplicator->xray().valueOrDefault())
                        continue;
                    // Layer geometry is global, while affected damage is in output pixels.
                    const auto box = bar->m_geometry.copy().translate(-mon->m_position).scale(mon->m_scale).round();
                    consumers.push_back(box);
                }
            }
            for (const auto& window : Desktop::windowState()->windows()) {
                if (!window->mapped() || window->isHidden() || !window->alphaNonZero() || window->m_ruleApplicator->noBlur().valueOrDefault() ||
                    !window->m_workspace || (window->m_workspace != mon->m_activeWorkspace && window->m_workspace != mon->m_activeSpecialWorkspace))
                    continue;
                const auto& rule = window->m_ruleApplicator->xray();
                // A tiled window can use cached blur even when global xray is off.
                const bool cached = rule.hasValue() ? rule.valueOrDefault() : (*xray || (!window->isFloating() && !window->onSpecialWorkspace()));
                if (!cached)
                    continue;
                const auto& wlSurface = window->wlSurface();
                const auto resource = wlSurface ? wlSurface->resource() : nullptr;
                if (!resource)
                    continue;
                const auto transparency = window->presentation().alphaTotal() * window->m_workspace->m_alpha->value();
                const auto& texture = resource->m_current.texture;
                if (transparency < 1.F || (wlSurface->small() && !wlSurface->m_fillIgnoreSmall) ||
                    (texture && !texture->m_opaque && texture->m_type != Render::TEXTURE_RGBX &&
                     !CRegion{CBox{{}, resource->m_current.size}}.subtract(resource->m_current.opaque).empty()))
                    consumers.push_back(window->getFullWindowBoundingBox().translate(-mon->m_position).scale(mon->m_scale).round());
            }
            return consumers;
        }

        void armBlurTimer() {
            std::optional<Time::steady_tp> first;
            for (const auto& [id, update] : m_blur)
                if (update.due && (!first || *update.due < *first))
                    first = update.due;
            if (first == m_blurWake || !g_pEventLoopManager)
                return;
            if (!m_blurTimer) {
                if (!first)
                    return;
                // Plugins can load during compositor startup, before its event loop is ready.
                m_blurTimer = makeShared<CEventLoopTimer>(std::nullopt, [this](SP<CEventLoopTimer>, void*) {
                    guard([&] { flushDueBlur(); });
                }, nullptr);
                g_pEventLoopManager->addTimer(m_blurTimer);
            }
            m_blurWake = first;
            m_blurTimer->updateTimeout(first ? std::optional{std::max(Time::steady_dur::zero(), *first - Time::steadyNow())} : std::nullopt);
        }

        bool requestBlur(const PHLMONITOR& mon, BlurUpdate& update, Time::steady_tp now, BlurTrigger trigger = BlurTrigger::Commit) {
            update.due.reset();
            if (update.requested || update.pending.empty())
                return false;
            const auto& pass = passInfo();
            const bool heldIdle = pass.blurHold && pass.blurIdleFPS > 0;
            const auto consumers = cachedBlurConsumers(mon);
            auto affected = update.pending.copy();
            g_pHyprRenderer->expandBlurDamage(affected);
            if (pass.blurHold || pass.blurIdleFPS > 0) {
                const auto pos = Pointer::mgr()->position();
                if (update.pointer != pos) {
                    update.pointer = pos;
                    update.lastMotion = now;
                }
                if (std::ranges::any_of(consumers, [&](const auto& box) {
                        return std::ranges::find(update.consumers, box) == update.consumers.end() && !affected.copy().intersect(box).empty();
                    }))
                    update.release |= BLUR_CONSUMER;
                update.consumers = consumers;
                if (!mon->logicalBox().containsPoint(pos))
                    update.release |= BLUR_POINTER_EXIT;
            } else {
                update.pointer.reset();
                update.consumers.clear();
            }
            if (std::ranges::none_of(consumers, [&](const auto& box) { return !affected.copy().intersect(box).empty(); }))
                return false;
            // Show the new idle picture once, and catch up once on wake before holding motion again.
            if (update.idleFrozen != heldIdle)
                update.release |= heldIdle ? BLUR_IDLE_ENTRY : BLUR_WAKE;
            if (heldIdle && !update.release)
                return false;
            const auto holdUntil = update.lastMotion + std::chrono::milliseconds(pass.blurQuietMs);
            if (pass.blurHold && !update.release && now < holdUntil) {
                // A quiet effect may submit no more frames. Poll while a refresh is owed, including monitor exits.
                update.due = std::min(holdUntil, now + std::chrono::milliseconds(100));
                return false;
            }
            int fps = pass.blurFPS;
            if (pass.blurIdleFPS > 0)
                fps = fps ? std::min(fps, pass.blurIdleFPS) : pass.blurIdleFPS;
            if (update.release)
                fps = 0;
            const auto earliest = fps ? update.lastRequest + std::chrono::duration_cast<Time::steady_dur>(std::chrono::duration<double>(1.0 / fps)) : now;
            // At RENDER_PRE Hyprland has already checked the dirty flag. Hand off to the event loop.
            if (trigger == BlurTrigger::Render || now < earliest) {
                update.due = std::max(now, earliest);
                return false;
            }
            if (m_traceBlur) {
                const auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(now.time_since_epoch()).count();
                std::fprintf(stderr,
                             "outline blur request t=%lld output=%s via=%s reasons=%s%s%s%s%s%s idle_fps=%d dirty=%d\n",
                             static_cast<long long>(ms), mon->m_name.c_str(), trigger == BlurTrigger::Timer ? "timer" : "commit",
                             update.release ? "" : "regular,", update.release & BLUR_IDLE_ENTRY ? "idle-entry," : "",
                             update.release & BLUR_WAKE ? "wake," : "", update.release & BLUR_CONSUMER ? "consumer," : "",
                             update.release & BLUR_POINTER_EXIT ? "pointer-exit," : "",
                             update.release & BLUR_SURFACE_REMOVED ? "surface-removed," : "", pass.blurIdleFPS, mon->m_blurFBDirty);
            }
            update.lastRequest = now;
            update.requested = true;
            update.idleFrozen = heldIdle;
            update.release = 0;
            blurAgain(update.layer, mon, update.pending);
            return true;
        }

        // Pacer can make just the changed part of the cached blur again. Without Pacer, or when it says no,
        // the whole output is blurred and redrawn.
        static void blurAgain(const PHLLSREF& layer, const PHLMONITOR& mon, const CRegion& changed) {
            if (mon->m_blurFBDirty)
                return;
            auto args = std::format("changed {:x}", reinterpret_cast<uintptr_t>(layer.get()));
            (changed.copy().getRects().size() > 16 ? CRegion{changed.copy().getExtents()} : changed).forEachRect([&](const auto& r) {
                args += std::format(" {} {} {} {}", r.x1, r.y1, r.x2 - r.x1, r.y2 - r.y1);
            });
            if (!layer || HyprlandAPI::invokeHyprctlCommand("pacerpreblur", args) != "ok\n")
                mon->m_blurFBDirty = true;
        }

        void flushDueBlur() {
            m_blurWake.reset();
            const auto now = Time::steadyNow();
            std::erase_if(m_blur, [](const auto& entry) { return entry.second.monitor.expired(); });
            for (auto& [id, update] : m_blur) {
                if (!update.due || *update.due > now)
                    continue;
                if (const auto mon = update.monitor.lock(); mon && requestBlur(mon, update, now, BlurTrigger::Timer)) {
                    // The last child commit may already have been presented when the timer fires.
                    mon->addDamage(CBox{update.pending.getExtents().pos(), {1, 1}});
                }
            }
            armBlurTimer();
        }

        void refreshBlur(const PHLLS& ls, const PHLMONITOR& mon, const CRegion& damage, bool release = false) {
            if (ls->m_layer > 1 || damage.empty())
                return;
            auto& update = m_blur[mon->m_id];
            update.monitor = mon;
            update.layer = ls;
            if (update.requested) // the rebuild asked for has not run yet: it has to cover this too
                blurAgain(update.layer, mon, damage);
            if (update.pending.empty()) {
                const auto& pass = passInfo();
                if (pass.blurHold || pass.blurIdleFPS > 0)
                    update.consumers = cachedBlurConsumers(mon);
            }
            update.pending.add(damage);
            if (release)
                update.release |= BLUR_SURFACE_REMOVED;
            requestBlur(mon, update, Time::steadyNow());
            armBlurTimer();
        }

        void observeBlur(const PHLMONITOR& mon, bool afterRender) {
            const auto it = m_blur.find(mon->m_id);
            if (m_traceBlur && !afterRender && mon->m_blurFBDirty && mon->m_blurFBShouldRender) {
                const auto ms = std::chrono::duration_cast<std::chrono::milliseconds>(Time::steadyNow().time_since_epoch()).count();
                std::fprintf(stderr, "outline blur render t=%lld output=%s source=%s\n", static_cast<long long>(ms),
                             mon->m_name.c_str(), it != m_blur.end() && it->second.requested ? "outline" : "native");
            }
            if (it == m_blur.end() || it->second.pending.empty())
                return;
            auto& update = it->second;
            if (afterRender) {
                if (update.rebuilding && !mon->m_blurFBDirty) {
                    const auto& pass = passInfo();
                    update.idleFrozen = pass.blurHold && pass.blurIdleFPS > 0;
                    update.pending.clear();
                    update.requested = false;
                    update.release = 0;
                    update.due.reset();
                    armBlurTimer();
                }
                return;
            }
            update.rebuilding = mon->m_blurFBDirty && mon->m_blurFBShouldRender;
            // A new window or bar may move over changes that the old cache never had to show.
            const auto& pass = passInfo();
            if (!update.rebuilding && !update.requested && (!update.due || pass.blurHold || pass.blurIdleFPS > 0)) {
                requestBlur(mon, update, Time::steadyNow(), BlurTrigger::Render);
                if (update.due)
                    armBlurTimer();
            }
        }

        void committed(const PHLLS& ls, bool childCommit = false) {
            if (!ls)
                return;
            const auto mon = ls->m_monitor.lock();
            if (!mon)
                return;
            const auto t = tracked(ls);
            if (t == m_tracked.end())
                return;
            const auto child = t->child.lock();
            SP<Render::ITexture> tex;
            const int n = strips(*t, ls, mon, tex);
            // Only a front strip that the effect fills needs the cursor under it; but the plugin cannot tell an
            // empty strip from a full one, so any buffer with extra strips holds the lock.
            setLocked(mon, n >= 2);
            CRegion frontDamage, passDamage;
            bool extraReported = false;
            if (childCommit && child && child->m_mapped) {
                CRegion damage{CBox{{}, mon->m_transformedSize}};
                const auto& state = child->m_current;
                const auto& callbacks = state.callbacks;
                CRegion reported;
                std::erase_if(t->damage, [&](const auto& d) {
                    const auto frame = d.frame.lock();
                    if (!frame)
                        return true;
                    if (std::ranges::find(callbacks, frame) == callbacks.end())
                        return false;
                    reported.add(d.pixels);
                    return true;
                });
                const auto source = state.viewport.hasSource ? state.viewport.source : CBox{{}, state.bufferSize};
                if (!reported.empty())
                    damage = stripDamage(reported, source, mon);
                if (n >= 2 && state.viewport.hasSource && !reported.empty() && source.y == (n - 1) * source.h) {
                    auto strip = source.copy().translate({0.0, -source.h});
                    frontDamage = stripDamage(reported, strip, mon);
                    // The slot supplies a marker when the front strip would otherwise be empty.
                    extraReported = !frontDamage.empty();
                    if (extraReported) {
                        for (int i = 2; i < n; i++) {
                            strip.translate({0.0, -source.h});
                            passDamage.add(stripDamage(reported, strip, mon));
                        }
                    }
                }
                // Hyprland 0.57 clips a cropped surface's damage to the viewport source but doesn't
                // subtract the source origin. Map the visible frame back to the output ourselves.
                if (child->m_current.viewport.hasSource && !damage.empty())
                    mon->addDamage(damage);
                refreshBlur(ls, mon, damage);
            }
            t->stripSize = {};
            if (extraReported && n == 3 && child->m_current.viewport.source.size() == mon->m_transformedSize && !passDamage.empty()) {
                t->stripSize = mon->m_transformedSize;
                t->frontBounds = frontDamage.getExtents().expand(2);
                t->heatBounds = passDamage.getExtents().expand(2);
            }
            if (n >= 2) {  // the box the effect says it can touch, around the pointer
                const auto pos = Pointer::mgr()->position() - mon->m_position;
                const double r = passInfo().reach;
                const auto reach = CBox{pos.x - r, pos.y - r, 2 * r, 2 * r}.scale(mon->m_scale).round();
                CRegion passArea{reach};
                if (childCommit && !t->previousReach.empty())
                    passArea.add(t->previousReach);
                if (extraReported) {
                    // The reach clips the distortion and glitch passes. The front strip has no such clip.
                    frontDamage.add(passDamage.intersect(passArea));
                    mon->addDamage(frontDamage);
                } else
                    mon->addDamage(passArea);
                t->previousReach = reach;
            } else {
                t->previousReach = {};
            }
        }

        // Three moments an effect may use for accents, as CLOCK_MONOTONIC seconds on one line of
        // $XDG_RUNTIME_DIR/hyprbro/pulse.<signature>: the last mouse button press, the last key press, the last
        // window that opened. Only the time is ever written, never which button or key, key presses at most four
        // times a second, and nothing at all unless a mouse effect's surface is up.
        void pulse(int which, double atMostEvery) {
            if (m_tracked.empty())
                return;
            struct timespec ts;
            clock_gettime(CLOCK_MONOTONIC, &ts);
            const double now = ts.tv_sec + ts.tv_nsec / 1e9;
            if (now - m_pulse[which] < atMostEvery)
                return;
            m_pulse[which] = now;
            const char* rt = getenv("XDG_RUNTIME_DIR");
            if (!rt || !*rt || !g_pCompositor)
                return;
            const std::string path = std::string(rt) + "/hyprbro/pulse." + g_pCompositor->m_instanceSignature, tmp = path + ".tmp";
            const int         fd   = open(tmp.c_str(), O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC | O_NOFOLLOW, 0600);
            if (fd < 0)
                return;
            char      line[96];
            const int n = snprintf(line, sizeof line, "%.3f %.3f %.3f\n", m_pulse[0], m_pulse[1], m_pulse[2]);
            const bool ok = write(fd, line, n) == n;
            close(fd);
            if (!ok || rename(tmp.c_str(), path.c_str()) != 0)
                unlink(tmp.c_str());
        }

        // What the effect last said about its pass (defaults when it said nothing).
        const PassInfo& passInfo() {
            const char* rt = getenv("XDG_RUNTIME_DIR");
            if (!rt || !*rt || !g_pCompositor)
                return m_pass;
            const std::string path = std::string(rt) + "/hyprbro/fx-pass." + g_pCompositor->m_instanceSignature;
            struct stat       st;
            if (stat(path.c_str(), &st) != 0) {
                m_passTime = {};
                return m_pass = PassInfo{};
            }
            if (st.st_mtim.tv_sec == m_passTime.tv_sec && st.st_mtim.tv_nsec == m_passTime.tv_nsec)
                return m_pass;
            m_passTime = st.st_mtim;
            PassInfo p;
            if (FILE* f = fopen(path.c_str(), "r")) {
                char line[512];
                while (fgets(line, sizeof line, f)) {
                    char  key[16] = "";
                    int   used    = 0;
                    float v[15]   = {};
                    if (sscanf(line, "%15s%n", key, &used) != 1)
                        continue;
                    int         n = 0;
                    const char* c = line + used;
                    for (int step = 0; n < 15 && sscanf(c, "%f%n", &v[n], &step) == 1; c += step)
                        n++;
                    for (int i = 0; i < n; i++)
                        if (!std::isfinite(v[i]))
                            v[i] = 0;
                    const std::string_view k = key;
                    if (k == "reach" && n >= 1)
                        p.reach = std::clamp(v[0], 16.F, REACH_MAX);
                    else if (k == "redraw" && n >= 1)
                        p.redraw = std::clamp(v[0], 0.F, 100000.F);
                    else if (k == "bleed" && n >= 1)
                        p.bleed = std::clamp(v[0], 0.F, PASS_BLEED_MAX);
                    else if (k == "blur_fps" && n >= 1)
                        p.blurFPS = std::clamp(v[0], 0.F, 240.F);
                    else if (k == "blur_idle_fps" && n >= 1)
                        p.blurIdleFPS = std::clamp(v[0], 0.F, 30.F);
                    else if (k == "blur_hold" && n >= 1)
                        p.blurHold = v[0] > 0;
                    else if (k == "blur_quiet_ms" && n >= 1)
                        p.blurQuietMs = std::clamp(v[0], 50.F, 5000.F);
                    else if (k == "range" && n >= 4) {
                        p.offsetSmooth = std::clamp(v[0], 0.F, 512.F);
                        p.offsetHard   = std::clamp(v[1], 0.F, 512.F);
                        p.splitSmooth  = std::clamp(v[2], 0.F, 512.F);
                        p.splitHard    = std::clamp(v[3], 0.F, 512.F);
                    } else if (k == "stale" && n >= 1)
                        p.stale = v[0] > 0.5F;
                    else if (k == "fine" && n >= 1)
                        p.fine = 1.F + std::clamp(v[0], 0.F, 1.F);
                    else if (k == "ramp" && n >= 15)
                        std::copy(v, v + 15, p.ramp);
                    else if (k == "add" && n >= 9)
                        std::copy(v, v + 9, p.add);
                }
                fclose(f);
            }
            return m_pass = p;
        }

        // Render only after a frame has been scheduled. A displaced destination depends on nearby
        // source pixels even if it lies outside the pending damage.
        void widen(const PHLMONITOR& mon) {
            for (const auto& t : m_tracked) {
                const auto ls = t.layer.lock();
                if (!ls || ls->m_monitor.lock() != mon)
                    continue;
                SP<Render::ITexture> tex;
                const int n = strips(t, ls, mon, tex);
                if (n < 3)
                    continue;

                const auto& pass = passInfo();
                const auto pos   = Pointer::mgr()->position() - mon->m_position;
                const CBox whole{0, 0, mon->m_transformedSize.x, mon->m_transformedSize.y};
                if (pass.redraw >= 1000) {
                    mon->addDamage(whole);
                    return;
                }
                float bleed = pass.bleed;
                if (bleed < 0) {
                    bleed = pass.offsetSmooth + pass.splitSmooth;
                    if (n >= 4)
                        bleed = std::max(bleed, pass.offsetHard + pass.splitHard) + 16.F;
                }
                if (bleed > 0) {
                    // getBufferDamage(1) is the pending region without older swapchain damage.
                    // Allow for texture filtering and for a destination to read through both stages.
                    const int pad = 2 * (int(std::ceil(bleed * mon->m_scale)) + 1);
                    const float r = pass.reach;
                    auto area = CBox{pos.x - r, pos.y - r, 2.F * r, 2.F * r}.scale(mon->m_scale).round().intersection(whole);
                    // A source change can only bend destinations with a nonneutral offset.
                    if (n == 3 && t.stripSize == whole.size())
                        area = area.intersection(t.heatBounds);
                    auto pending = mon->m_damage.getBufferDamage(1);
                    auto extra = pending.copy().intersect(area.copy().expand(pad));
                    if (!extra.empty()) {
                        extra.expand(pad).intersect(area).subtract(pending);
                        if (!extra.empty())
                            mon->addDamage(extra);
                    }
                }
                if (pass.redraw > 0) {
                    const int r = pass.redraw;
                    mon->addDamage(CBox{pos.x - r, pos.y - r, 2.0 * r, 2.0 * r}.scale(mon->m_scale).round());
                }
                return;
            }
        }

        void draw(const PHLMONITOR& mon, Render::CRenderContext& ctx, bool underWindows) {
            // Nothing of the desktop goes over the lock screen. The pass's copies hold its last picture: they go too.
            if (g_pSessionLockManager && g_pSessionLockManager->isSessionLocked()) {
                m_distorter.rest(mon->m_id);
                return;
            }
            bool heat = false;
            for (const auto& t : m_tracked) {
                const auto ls = t.layer.lock();
                if (!ls || ls->m_monitor.lock() != mon)
                    continue;
                SP<Render::ITexture> tex;
                const int            n = strips(t, ls, mon, tex);
                if (n < 2)
                    continue;
                const auto size = mon->m_transformedSize;
                if (n >= 3) {  // heat: under the windows now, or over everything at the last moment (before the front strip)
                    const auto   pos   = Pointer::mgr()->position() - mon->m_position;  // monitor-local logical
                    const auto&  pass  = passInfo();
                    const double reach = pass.reach;
                    CBox         logical{pos.x - reach, pos.y - reach, 2 * reach, 2 * reach};
                    CBox       px = logical.copy().scale(mon->m_scale).round();
                    px          = px.intersection(CBox{0, 0, size.x, size.y});
                    // Continue refreshing both unbent copies across the full frame damage.
                    // Only the distortion write is bounded. UVs stay in monitor coordinates.
                    if (n == 3 && t.stripSize == size) {
                        if (const auto clipped = px.intersection(t.heatBounds); clipped.w >= 2 && clipped.h >= 2)
                            px = clipped;
                    }
                    SP<Render::ITexture> cursorTex;
                    CBox                 cursorPx;
                    if (!underWindows && g_pHyprRenderer->shouldRenderCursor()) {  // the software cursor is already in this frame
                        cursorTex = Pointer::mgr()->getCurrentCursorTexture();
                        cursorPx  = Pointer::mgr()->getCursorBoxGlobal().translate(-mon->m_position).scale(mon->m_scale).round();
                    }
                    if (px.w >= 2 && px.h >= 2) {
                        heat = true;
                        g_pHyprRenderer->addPassElement(ctx, makeUnique<CDistortPassElement>(&m_distorter, tex, px, logical, mon->m_scale, !underWindows, n, pass, cursorTex, cursorPx));
                    }
                }
                if (underWindows)
                    continue;
                CTexPassElement::SRenderData data;
                data.tex = tex;
                if (n == 3 && t.stripSize == size)
                    data.clipBox = t.frontBounds;
                // The whole buffer at monitor scale, placed so that its front strip lands on the screen.
                data.box = CBox{0.0, -(n - 2) * size.y, size.x, n * size.y};
                g_pHyprRenderer->addPassElement(ctx, makeUnique<CTexPassElement>(std::move(data)));
                // The layer can be hidden under fullscreen while its extra strips are visible here.
                if (Fullscreen::controller()->hasFullscreen(mon, true)) {
                    const auto child = t.child.lock();
                    const auto surface = child && child->m_mapped ? child : ls->resource();
                    surface->frame(Time::steadyNow());
                }
            }
            if (!heat && underWindows)
                m_distorter.rest(mon->m_id);
        }

        PassInfo                   m_pass;
        struct timespec            m_passTime = {};
        Distorter                  m_distorter;
        std::vector<Tracked>       m_tracked;
        std::vector<PHLMONITORREF> m_locked;
        std::map<MONITORID, BlurUpdate> m_blur;
        SP<CEventLoopTimer> m_blurTimer;
        std::optional<Time::steady_tp> m_blurWake;
        CHyprSignalListener        m_opened, m_closed, m_stage, m_button, m_motion, m_key, m_window;
        double                     m_pulse[3] = {0, 0, 0};
        bool                       m_dead = false;
        const bool                 m_traceBlur = [] {
            const char* value = std::getenv("OUTLINE_BLUR_TRACE");
            return value && std::string_view(value) == "1";
        }();
    };

    std::unique_ptr<Feed>  feed;
    std::unique_ptr<Front> front;
}

#pragma GCC visibility pop

APICALL EXPORT std::string PLUGIN_API_VERSION() {
    return HYPRLAND_API_VERSION;
}

APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE handle) {
    const PLUGIN_DESCRIPTION_INFO info{"hypr-outline", "BrOS cursor shape feed for mouse effects", "HyprBro", "0.1.0"};
    if (std::string_view(__hyprland_api_get_hash()) != __hyprland_api_get_client_hash())
        return info;
    try {
        std::string why;
        if (hbsafety::versionAllowed(HyprlandAPI::getHyprlandVersion(handle).tag, why)) {
            auto candidate = std::make_unique<Feed>();
            if (candidate->start())
                feed = std::move(candidate);
            const char* off = getenv("HYPRBRO_OUTLINE_FRONT");
            if (feed && !(off && std::string_view(off) == "off")) {
                auto drawer = std::make_unique<Front>();
                if (drawer->start()) {
                    front = std::move(drawer);
                    feed->enableSubsurface();
                }
            }
        }
    } catch (...) {
        // Stay inert: the effects fall back to their built-in arrow.
        std::fputs("hypr-outline: plugin startup guard caught an exception\n", stderr);
    }
    return info;
}

APICALL EXPORT void PLUGIN_EXIT() {
    front.reset();
    feed.reset();
}
