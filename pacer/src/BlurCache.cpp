// Live blur cache (plugin:pacer:live_blur_cache, on by default).
//
// Hyprland 0.57 blurs the area behind a window or bar again on every frame that touches it, unless the
// window is tiled and the glass can come from the one shared, pre-blurred wallpaper. Floating windows never
// can, and the acrylic glass never can either: its rim follows the shape of each window. An app that paints
// a few pixels then costs a full prepare + Kawase + finish pass over its damage plus the blur radius, and so
// does every turn of a rotating border, although nothing behind the glass has changed.
//
// This module keeps the finished blur of each such surface and hands it back while nothing behind changed:
//   * CRenderPass::render: walk the pass from the bottom up and compare every element with the same element of
//     the previous frame. `dirty` collects the damage that falls on elements that did change. For a surface
//     with live blur, everything within the blur radius of `dirty` leaves the part of its kept blur that is
//     still good. When the area this frame draws is all still good, the surface is marked for reuse.
//   * CSurfacePassElement::needsLiveBlur: false for a marked surface. The pass then neither widens the damage
//     by the blur radius nor captures the backdrop.
//   * IHyprRenderer::blurMainFramebuffer (called from PreBlur's hook): returns the kept blur for a marked
//     surface. When only part of it is out of date, as behind a mouse effect, the original runs on that part
//     and the rest is kept. For any other live blur it runs the original and copies the result.
//
//   * CSurfacePassElement::opaqueRegion: a window whose kept blur is handed back is solid, although the window is
//     not. The blur is laid down at full strength and the window over it, so nothing below shows. The pass then
//     leaves out the wallpaper, the shadow and other windows there, as it does under an opaque window.
//
// A border's turn is no reason to blur the glass next to it: what that glass shows of the border changes by 3 levels
// of 255 at most. The glass owes it, and pays with the next frame that draws something else there (SKept::owed).
//
// The kept pixels are copies of what Hyprland's own blur wrote, in a texture of the monitor's size, so they
// are sampled exactly like the original. Surfaces that don't overlap share one texture. The rest of the pass
// relies on what Hyprland itself relies on: whatever changes on screen is damaged. Elements this file does not
// know (other plugins', snapshots, transformed windows) count as changed every frame. Zoomed, rotated or
// mirrored monitors, captures, isolated scenes and render modifiers use Hyprland's path unchanged.

#include "Pacer.hpp"
#include "Access.hpp"
#include "PassElements.hpp"

#include <hyprland/src/config/ConfigValue.hpp>
#include <hyprland/src/desktop/view/LayerSurface.hpp>
#include <hyprland/src/desktop/view/WLSurface.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>
#include <hyprland/src/desktop/view/window/WindowPresentation.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/protocols/core/Compositor.hpp>
#include <hyprland/src/render/Context.hpp>
#include <hyprland/src/render/Framebuffer.hpp>
#include <hyprland/src/render/OpenGL.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/render/gl/GLFramebuffer.hpp>
#include <hyprland/src/render/pass/BackdropScopePassElement.hpp>
#include <hyprland/src/render/pass/BorderPassElement.hpp>
#include <hyprland/src/render/pass/ClearPassElement.hpp>
#include <hyprland/src/render/pass/InnerGlowPassElement.hpp>
#include <hyprland/src/render/pass/Pass.hpp>
#include <hyprland/src/render/pass/ShadowPassElement.hpp>
#include <hyprland/src/render/pass/SurfacePassElement.hpp>
#include <hyprland/src/render/pass/TexPassElement.hpp>

#include <GLES3/gl32.h>
#include <drm_fourcc.h>

#include <algorithm>
#include <bit>
#include <chrono>
#include <cmath>
#include <cstring>
#include <format>
#include <unordered_map>

using namespace Pacer;
using namespace Hyprutils::Math;

namespace {
    using FRender    = CRegion (*)(Render::CRenderPass*, Render::CRenderContext&, const CRegion&);
    using FNeedsLive = bool (*)(CSurfacePassElement*, Render::CRenderContext&);
    using FOpaque    = CRegion (*)(CSurfacePassElement*, Render::CRenderContext&);

    CFunctionHook*   g_render    = nullptr;
    CFunctionHook*   g_needsLive = nullptr;
    CFunctionHook*   g_opaque    = nullptr;

    constexpr size_t MAX_TEXTURES = 3;                        // per monitor: overlapping surfaces need their own
    constexpr int    MAX_UNUSED   = 4;                        // copies in a row nobody used, before copying stops
    constexpr auto   KEEP_UNUSED  = std::chrono::seconds(10); // before an unused texture is freed
    constexpr auto   FILL_EVERY   = std::chrono::seconds(1);  // at most: redraw a whole glass to have all of its blur
    using Clock                   = std::chrono::steady_clock;

    // ---- change detection ----

    struct SHash {
        uint64_t v = 0xcbf29ce484222325ULL;
        void     bits(uint64_t x) {
            v = std::rotl(v ^ x, 23) * 0x9E3779B97F4A7C15ULL;
        }
        template <typename T>
        SHash& operator<<(const T& x) {
            if constexpr (std::is_floating_point_v<T>)
                bits(std::bit_cast<uint64_t>(sc<double>(x)));
            else if constexpr (std::is_pointer_v<T>)
                bits(rc<uintptr_t>(x));
            else
                bits(sc<uint64_t>(x));
            return *this;
        }
        SHash& operator<<(const Vector2D& x) {
            return *this << x.x << x.y;
        }
        SHash& operator<<(const CBox& x) {
            return *this << x.x << x.y << x.w << x.h << x.rot;
        }
        SHash& operator<<(const CHyprColor& x) {
            return *this << x.r << x.g << x.b << x.a;
        }
        SHash& operator<<(const Config::CGradientValueData& x) {
            *this << x.m_colors.size() << x.m_angle;
            for (const auto& c : x.m_colors)
                *this << c;
            return *this;
        }
        SHash& operator<<(const Render::SWindowRenderPresentation& x) {
            return *this << x.workspaceOffset << x.floatingOffset << x.workspaceAlpha << x.alpha << x.fadeAlpha << x.workspaceOffsetAnimating << x.alphaVisible
                         << x.workspaceScene;
        }
    };

    // Buffers are reused, so the same texture can carry new pixels: count each surface's commits.
    struct SCommits {
        WP<CWLSurfaceResource> surface;
        uint64_t               count = 0;
        CHyprSignalListener    listener;
    };
    std::unordered_map<CWLSurfaceResource*, UP<SCommits>> g_commits;
    uint64_t                                              g_commitSerial = 1;
    uint64_t                                              g_unknown      = 1; // a value never seen before

    uint64_t commitsOf(const SP<CWLSurfaceResource>& surface) {
        auto& c = g_commits[surface.get()];
        if (!c || c->surface.get() != surface.get()) {
            c           = makeUnique<SCommits>();
            c->surface  = surface;
            c->count    = g_commitSerial++;
            c->listener = surface->m_events.commit.listen([raw = c.get()] { raw->count = g_commitSerial++; });
        }
        return c->count;
    }

    struct SElement {
        uint64_t id      = 0; // which element
        uint64_t content = 0; // what it looks like
        CBox     box;         // where it can draw, monitor pixels
        uint64_t angleless = 0; // a border's look without its angle
    };

    void hashWindowLook(SHash& h, const PHLWINDOW& w) {
        if (!w)
            return;
        auto& P = w->presentation();
        h << w->position(Desktop::View::IGeometric::GEOMETRIC_CURRENT) << w->size(Desktop::View::IGeometric::GEOMETRIC_CURRENT) << P.rounding() << P.roundingPower()
          << P.borderSize() << P.dimPercent() << P.notRespondingTint();
    }

    void hashGradient(SHash& h, const CAnimatedDecorationGradient& g) {
        const auto S = g.renderState();
        h << S.current << S.previous << S.progress << S.transitioning;
    }

    SElement describe(Render::CRenderContext& ctx, IPassElement* el, const CBox& mon, double scale) {
        SElement out;
        SHash    id, look;
        out.box = mon;
        id << sc<int>(el->type());

        switch (el->type()) {
            case EK_SURFACE: {
                auto&      d    = sc<CSurfacePassElement*>(el)->m_data;
                const auto SURF = Desktop::View::CWLSurface::fromResource(d.surface);
                id << d.surface.get() << d.mainSurface << d.popup << d.surfaceCounter;
                look << commitsOf(d.surface) << d.texture.get() << d.pos << d.localPos << d.w << d.h << d.rounding << d.roundingPower << d.dontRound << d.alpha << d.fadeAlpha << d.blur
                     << d.squishOversized << d.clipBox << d.discardMode << d.discardOpacity << d.workspacePresentation;
                if (SURF)
                    look << SURF->m_alphaModifier << SURF->m_overallOpacity << SURF->m_hasBackgroundEffect;
                hashWindowLook(look, d.pWindow);
                if (const auto BB = el->boundingBox(ctx))
                    out.box = BB->copy().scale(scale).expand(2);
                break;
            }
            case EK_SHADOW: {
                const auto& d = sc<CShadowPassElement*>(el)->m_data;
                id << d.deco.get();
                look << d.a << d.presentation;
                if (d.deco) {
                    hashGradient(look, Access::gradient(*d.deco));
                    hashWindowLook(look, Access::window(*d.deco).lock());
                }
                break;
            }
            case EK_INNER_GLOW: {
                const auto& d = sc<CInnerGlowPassElement*>(el)->m_data;
                id << d.deco.get();
                look << d.a << d.presentation;
                if (d.deco) {
                    hashGradient(look, Access::gradient(*d.deco));
                    hashWindowLook(look, Access::window(*d.deco).lock());
                }
                break;
            }
            case EK_BORDER: {
                const auto& d = sc<CBorderPassElement*>(el)->m_data;
                id << d.window.get();
                look << d.box << d.hasGrad2 << d.lerp << d.a << d.round << d.borderSize << d.outerRound << d.roundingPower;
                for (const auto* g : {&d.grad1, &d.grad2}) {
                    look << g->m_colors.size();
                    for (const auto& c : g->m_colors)
                        look << c;
                }
                out.angleless = look.v;
                look << d.grad1.m_angle << d.grad2.m_angle;
                break;
            }
            case EK_CLEAR: look << sc<CClearPassElement*>(el)->m_data.color; break;
            case EK_BACKDROP_SCOPE: id << sc<int>(sc<CBackdropScopePassElement*>(el)->action()); break;
            case EK_PRE_BLUR: break; // draws nothing on the monitor itself
            default:
                if (std::strcmp(el->passName(), "CPacerBorderBand") == 0)
                    break; // ours: only culls
                if (el->type() == EK_TEXTURE && std::strcmp(el->passName(), "CKickflipWall") == 0) {
                    const auto& d = sc<CTexPassElement*>(el)->m_data; // a still picture (kickflip/plugin/walls.cpp)
                    look << d.tex.get() << d.box << d.a;
                    break;
                }
                look << g_unknown++;
                if (const auto BB = el->boundingBox(ctx))
                    out.box = BB->copy().scale(scale).expand(2);
                break;
        }

        out.id      = id.v;
        out.content = look.v;
        return out;
    }

    // Every pixel a border can draw, monitor pixels: see exactDamage() in Border.cpp. The radius here is cut to whole pixels.
    CRegion ringOf(const CBorderPassElement::SBorderData& d, double scale) {
        const double THICK = std::round(d.borderSize * scale), CORNER = std::max(d.round + THICK, sc<double>(d.outerRound)) + 4;
        const CBox   QUAD = d.box.copy().expand(THICK);
        CRegion      ring = QUAD;
        ring.subtract(d.box);
        if (d.round > 0) {
            for (const double X : {QUAD.x, QUAD.x + QUAD.w - CORNER})
                for (const double Y : {QUAD.y, QUAD.y + QUAD.h - CORNER})
                    ring.add(CBox{X, Y, CORNER, CORNER}.intersection(QUAD));
        }
        return ring;
    }

    // ---- kept blurs ----

    struct STexture {
        SP<Render::IFramebuffer> fb;
        Clock::time_point        lastUse;
    };

    struct SKept {
        WP<CWLSurfaceResource> surface;
        uint64_t               key     = 0;  // everything the blur itself depends on, besides the backdrop
        CBox                   box;          // monitor pixels
        int                    texture = -1;
        CRegion                valid;        // where the kept blur is what Hyprland would compute now
        CRegion                changed;      // where this frame changed it
        CRegion                owed;         // still `valid`, but a border next to it has turned since
        bool                   settled = false; // same key as in the frame before
        bool                   reuse   = false; // this frame
        bool                   moving  = false; // what is behind it changed in this frame
        int                    unused  = 0;     // copies in a row that were never handed back
        Clock::time_point      filled;          // when all of it was last asked for
        uint64_t               frame   = 0;
    };

    struct SMonitor {
        PHLMONITORREF           mon;
        std::vector<SElement>   last;
        std::vector<UP<SKept>>  kept;
        std::array<STexture, MAX_TEXTURES> textures;
        uint64_t                frame = 0;
        CRegion                 fresh;              // damage of the coming frame alone, without that of the buffers before it
        bool                    preBlur = false;    // this pass also makes the shared blur, from what lies below the windows
        CRegion                 incomplete;         // glass drawn in this frame that must not be read for a blur to keep
        std::array<CRegion, Monitor::DAMAGE_RING_PREVIOUS_LEN> beside; // see plan(), of the frames before
    };
    std::unordered_map<Monitor::CMonitor*, SMonitor> g_monitors;

    SMonitor*                                        g_current = nullptr; // while its pass renders

    struct SStats {
        uint64_t frames = 0, reused = 0, partial = 0, blurred = 0, copied = 0, solid = 0, bypassed = 0, owed = 0, paid = 0;
        double   reusedPx = 0, blurredPx = 0;
        const char* lastBypass = "-";
    } g_stats;

#ifdef PACER_VERIFY_BLUR
    // Test builds (make EXTRA_CXXFLAGS=-DPACER_VERIFY_BLUR): nothing is reused. Hyprland computes every blur, and each
    // one this file would have reused is compared with the kept pixels.
    struct SVerify {
        uint64_t compared = 0, pixels = 0, off = 0, offByMore = 0, filters = 0;
        int      worst    = 0;
    } g_verify;

    std::vector<uint8_t> readBack(const SP<Render::IFramebuffer>& fb, const CBox& b) {
        std::vector<uint8_t>                 px(sc<size_t>(b.w * b.h) * 4);
        const auto                           GL = g_pHyprRenderer->glBackend();
        Render::GL::CFramebufferBindingGuard guard{GL};
        GL->bindFramebuffer(GL_READ_FRAMEBUFFER, dynamicPointerCast<Render::GL::CGLFramebuffer>(fb)->getFBID());
        glReadPixels(b.x, b.y, b.w, b.h, GL_RGBA, GL_UNSIGNED_BYTE, px.data());
        return px;
    }

    // Hyprland's blur never sets the enlarging filter of the pooled buffers it draws through, and its own copies leave
    // some of them on "nearest". The same blur then comes out up to 3 levels different, by which buffers it gets.
    // Give every blur of a test build the filter the buffers are made with, so that only real differences are left.
    void sameFilters(Render::CRenderContext& ctx) {
        std::array<SP<Render::IFramebuffer>, 3> next; // the ones it will get
        for (auto& fb : next) {
            fb = ctx.m_data.pMonitor->resources()->getUnusedWorkBuffer();
            if (!fb || !fb->getTexture())
                continue;
            fb->getTexture()->bind();
            GLint now = 0;
            glGetTexParameteriv(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, &now);
            g_verify.filters += now != GL_LINEAR;
            fb->getTexture()->setTexParameter(GL_TEXTURE_MAG_FILTER, GL_LINEAR);
            fb->getTexture()->unbind();
        }
    }

    void verify(const SP<Render::IFramebuffer>& computed, const SP<Render::IFramebuffer>& kept, const CRegion& region) {
        g_verify.compared++;
        region.forEachRect([&](const auto& r) {
            const CBox B = {sc<double>(r.x1), sc<double>(r.y1), sc<double>(r.x2 - r.x1), sc<double>(r.y2 - r.y1)};
            const auto X = readBack(computed, B), Y = readBack(kept, B);
            for (size_t i = 0; i < X.size(); i += 4) {
                int d = 0;
                for (size_t c = 0; c < 4; c++)
                    d = std::max(d, std::abs(X[i + c] - Y[i + c]));
                g_verify.pixels++;
                g_verify.off += d > 0;
                g_verify.offByMore += d > 1;
                g_verify.worst = std::max(g_verify.worst, d);
            }
        });
    }
#endif

    double area(const CRegion& r) {
        double a = 0;
        r.forEachRect([&a](const auto& b) { a += sc<double>(b.x2 - b.x1) * (b.y2 - b.y1); });
        return a;
    }

    bool contains(const CRegion& outer, const CRegion& inner) {
        return inner.copy().subtract(outer).empty();
    }

    void forget(SMonitor& m) {
        if (const auto MON = m.mon.lock()) {
            for (const auto& k : m.kept) {
                if (!k->owed.empty())
                    MON->addDamage(k->owed);
            }
        }
        m.last.clear();
        m.kept.clear();
    }

    SKept* keptFor(SMonitor& m, CWLSurfaceResource* surface) {
        for (auto& k : m.kept) {
            if (k->surface.get() == surface)
                return k.get();
        }
        return nullptr;
    }

    bool enabled() {
        return g_active && g_config.liveBlurCache && g_config.liveBlurCache->value();
    }

    // the kernel reaches a little beyond Hyprland's damage radius (see PreBlur.cpp)
    CRegion widened(const CRegion& r) {
        CRegion out = r.copy();
        if (!out.empty()) {
            g_pHyprRenderer->expandBlurDamage(out, 1.25F);
            out.expand(2);
        }
        return out;
    }

    // Why this pass must run untouched, or nullptr.
    const char* unusable(Render::CRenderContext& ctx, const PHLMONITOR& mon) {
        static auto PDEBUGPASS = CConfigValue<Config::INTEGER>("debug:pass");
        if (!mon || ctx.m_mode != Render::RENDER_MODE_NORMAL || ctx.readOnlyEffects())
            return "not a monitor's own frame";
        if (ctx.m_data.noSimplify || ctx.m_data.renderingTransformedSource || !ctx.m_data.renderModif.modifs.empty() || *PDEBUGPASS)
            return "modified render";
        if (mon->isMirror() || mon->m_transform != WL_OUTPUT_TRANSFORM_NORMAL || !mon->m_cursorZoom || mon->m_cursorZoom->value() != 1.F || ctx.m_data.mouseZoomFactor != 1.F)
            return "monitor rotated, mirrored or zoomed";
        if (g_pHyprRenderer->blurProviderIsAnimated(ctx))
            return "animated glass";
        return nullptr;
    }

    // Surfaces whose blur is one full copy of the backdrop: a window's or layer's main surface.
    // With alpha 1 and an opaque region Hyprland blurs only part of the box: leave those alone.
    bool cacheable(CSurfacePassElement* el) {
        const auto& d = el->m_data;
        if (d.popup || d.surfaceCounter != 0 || !d.surface || !d.texture || (!d.pWindow && !d.pLS))
            return false;
        const auto  SURF  = Desktop::View::CWLSurface::fromResource(d.surface);
        const float ALPHA = d.alpha * d.fadeAlpha * (SURF ? SURF->m_alphaModifier : 1.F);
        return ALPHA < 1.F || d.surface->m_current.opaque.empty();
    }

    uint64_t blurKey(CSurfacePassElement* el, const CBox& px, const PHLMONITOR& mon) {
        const auto& d    = el->m_data;
        const auto  SURF = Desktop::View::CWLSurface::fromResource(d.surface);
        SHash       h;
        h << px << d.pos << d.w << d.h << d.alpha << d.fadeAlpha << d.rounding << d.roundingPower << d.dontRound << d.workspacePresentation << mon->m_imageDescription.get();
        if (SURF) // Hyprland blurs with the surface's whole opacity as the strength
            h << SURF->m_alphaModifier << SURF->m_overallOpacity;
        return h.v;
    }

    // the subsurface a mouse effect is drawn on, below the windows
    bool isEffect(IPassElement* el) {
        if (el->type() != EK_SURFACE)
            return false;
        const auto& d = sc<CSurfacePassElement*>(el)->m_data;
        return !d.mainSurface && !d.popup && d.pLS && d.pLS->m_layer <= 1 /* bottom, background */;
    }

    // Decide, before Hyprland's pass runs, which live blurs can be answered from what we kept.
    // Returns the damage to draw. Hyprland widens it around every live blur it touches, and that also reaches the next
    // glass, say the bar above a window. A glass that keeps its blur is not widened any more, so what it did for its
    // neighbors is added here, for as many frames as an older output buffer can come back.
    CRegion plan(SMonitor& m, Render::CRenderContext& ctx, const PHLMONITOR& mon, const std::vector<IPassElement*>& elements, const CRegion& damage) {
        const CBox            MONBOX = {{}, mon->m_transformedSize};
        const double          SCALE  = mon->m_scale;
        std::vector<SElement> now;
        now.reserve(elements.size());

        bool preBlur = false, fullDamage = false;
        for (auto* el : elements) {
            preBlur    = preBlur || el->type() == EK_PRE_BLUR;
            fullDamage = fullDamage || el->requiresFullDamage(ctx);
        }
        const CRegion        DAMAGE = fullDamage ? CRegion{MONBOX} : damage.copy().intersect(MONBOX);
        const CRegion        FRESH  = m.fresh.empty() ? DAMAGE : m.fresh.copy().intersect(DAMAGE);
        m.fresh.clear();

        std::vector<CRegion> turns(elements.size()); // the ring of each border that did nothing but turn
        CRegion              other = fullDamage ? CRegion{MONBOX} : FRESH.copy(); // what this frame draws besides those
        for (size_t i = 0; i < elements.size(); i++) {
            const auto& e = now.emplace_back(describe(ctx, elements[i], MONBOX, SCALE));
            if (elements[i]->type() != EK_BORDER || i >= m.last.size() || m.last[i].id != e.id || m.last[i].content == e.content || m.last[i].angleless != e.angleless)
                continue;
            turns[i] = ringOf(sc<CBorderPassElement*>(elements[i])->m_data, SCALE).intersect(MONBOX);
            if (!fullDamage)
                other.subtract(turns[i]);
        }

        struct SChange {
            CRegion drawn, turned;
        };
        CRegion              dirty;         // where what has been drawn so far differs from last frame
        CRegion              turned;        // the same, for borders that only turned
        std::vector<SChange> scopes;        // both at each open backdrop scope: what a blur inside it sees
        bool                 broken = false; // the pass has other elements from here on
        CRegion              liveBoxes;     // logical, like CRenderPass::render's
        struct SCandidate {
            SKept*  kept;
            CBox    logical;
        };
        std::vector<SCandidate> candidates;
        CRegion                 beside; // glass that shows a change lying next to it, beyond the damage
        m.frame++;
        m.incomplete.clear();
        m.preBlur = preBlur;

        for (size_t i = 0; i < elements.size(); i++) {
            auto*       el = elements[i];
            const auto& e  = now[i];

            if (!broken && (i >= m.last.size() || m.last[i].id != e.id)) {
                broken = true;
                dirty.add(DAMAGE);
                for (auto& s : scopes)
                    s.drawn = dirty;
            }

            if (el->type() == EK_BACKDROP_SCOPE) {
                if (sc<CBackdropScopePassElement*>(el)->action() == CBackdropScopePassElement::eAction::BEGIN)
                    scopes.emplace_back(SChange{dirty, turned});
                else if (!scopes.empty())
                    scopes.pop_back();
                continue;
            }

            const bool LIVE = el->needsLiveBlur(ctx);
            if (LIVE) {
                const auto     BB      = el->boundingBox(ctx);
                const CBox     LOGICAL = BB.value_or(CBox{{}, mon->m_size});
                const CBox     GLASS   = LOGICAL.copy().scale(SCALE).round();
                auto*          surface = el->type() == EK_SURFACE ? sc<CSurfacePassElement*>(el) : nullptr;
                const bool     KEEPS   = surface && cacheable(surface);
                const CRegion& TURNED  = scopes.empty() ? turned : scopes.back().turned;
                CRegion        CHANGED = (scopes.empty() ? dirty : scopes.back().drawn).copy();
                CRegion        owes; // of a turn next to this glass. One right behind it shows, and counts as any other change.
                if (!TURNED.empty()) {
                    if (KEEPS && TURNED.copy().intersect(GLASS).empty())
                        owes = widened(TURNED).intersect(GLASS);
                    else
                        CHANGED.add(TURNED);
                }
                CRegion BACKDROP = widened(CHANGED);
                if (CRegion next = CHANGED.copy().subtract(GLASS); !next.empty()) {
                    g_pHyprRenderer->expandBlurDamage(next);
                    beside.add(next.intersect(GLASS));
                }

                if (KEEPS) {
                    const CBox     PX  = GLASS;
                    const uint64_t KEY = blurKey(surface, PX, mon);
                    SKept*         k   = keptFor(m, surface->m_data.surface.get());
                    if (!k) {
                        k          = m.kept.emplace_back(makeUnique<SKept>()).get();
                        k->surface = surface->m_data.surface;
                    }
                    if (!owes.empty()) {
                        k->owed.add(owes);
                        g_stats.owed++;
                    }
                    if (!k->owed.empty() && (broken || k->key != KEY || !BACKDROP.copy().intersect(PX).empty() || !other.copy().intersect(PX).empty())) {
                        beside.add(k->owed);
                        BACKDROP.add(k->owed);
                        k->owed.clear();
                        g_stats.paid++;
                    }
                    if (k->frame + 1 == m.frame && k->key == KEY && !broken) {
                        k->settled = true;
                        k->valid.subtract(BACKDROP);
                    } else {
                        k->settled = k->frame + 1 == m.frame && k->key == KEY;
                        k->valid.clear();
                        if (k->key != KEY)
                            k->texture = -1; // it may have moved over another one
                        k->key = KEY;
                        k->box = PX;
                    }
                    k->frame  = m.frame;
                    k->changed = BACKDROP.copy().intersect(PX);
                    k->moving  = !k->changed.empty();
                    k->reuse = k->settled && k->texture >= 0 && !k->valid.empty();
                    candidates.emplace_back(SCandidate{k, LOGICAL});
                } else
                    liveBoxes.add(LOGICAL);

                dirty.add(BACKDROP.copy().intersect(e.box)); // its glass shows the change
            } else if (preBlur && el->needsPrecomputeBlur(ctx))
                dirty.add(CRegion{e.box}.intersect(MONBOX));

            // A mouse effect repaints little and often: what the older output buffers still miss is no change for the blur.
            if (!turns[i].empty())
                turned.add(turns[i]);
            else if (!broken && m.last[i].content != e.content)
                dirty.add(CRegion{e.box}.add(m.last[i].box).intersect(isEffect(el) ? FRESH : DAMAGE));
        }
        m.last = std::move(now);
        std::erase_if(m.kept, [&m](const auto& k) { return k->frame != m.frame; });

        // The pass widens its damage around every live blur that is left, which can make another surface
        // draw outside what we kept of it. Same arithmetic as CRenderPass::render, until it settles.
        for (const auto& c : candidates) {
            if (!c.kept->reuse)
                liveBoxes.add(c.logical);
        }
        beside.intersect(MONBOX);
        CRegion toDraw = DAMAGE.copy().add(beside);
        for (const auto& r : m.beside)
            toDraw.add(r);
        std::ranges::rotate(m.beside, m.beside.end() - 1);
        m.beside.front() = std::move(beside);
        for (bool again = true; again;) {
            again          = false;
            CRegion drawn  = toDraw.copy();
            CRegion around = liveBoxes.copy();
            if (!around.empty()) {
                around.scale(SCALE).intersect(toDraw);
                g_pHyprRenderer->expandBlurDamage(around);
                g_pHyprRenderer->expandBlurDamage(around, 1.5F);
                drawn.add(around).intersect(MONBOX);
            }
            for (const auto& c : candidates) {
                if (!c.kept->reuse || contains(c.kept->valid, drawn.copy().intersect(c.kept->box)))
                    continue;
                c.kept->reuse = false;
                liveBoxes.add(c.logical);
                again = true;
            }
        }

        // Hyprland damages a window that opens without its shadow. Its glass is new, so this frame is widened far enough to
        // draw the shadow too, but only into this output buffer. The older ones need the same, and by then the glass is kept.
        if (broken) {
            CRegion around = liveBoxes.copy();
            around.scale(SCALE).intersect(FRESH.copy().add(m.beside.front()));
            if (!around.empty()) {
                g_pHyprRenderer->expandBlurDamage(around);
                m.beside.front().add(around.intersect(MONBOX));
            }
        }
        return toDraw;
    }

    int textureFor(SMonitor& m, const SKept& k) {
        for (size_t t = 0; t < MAX_TEXTURES; t++) {
            if (std::ranges::none_of(m.kept, [&](const auto& o) { return o.get() != &k && o->texture == sc<int>(t) && !o->box.intersection(k.box).empty(); }))
                return sc<int>(t);
        }
        return -1;
    }

    void keep(SMonitor& m, SKept& k, const SP<Render::IFramebuffer>& blurred, const CRegion& region) {
        const auto GL = g_pHyprRenderer->glBackend();
        if (!GL || !blurred || !blurred->getTexture() || region.empty())
            return;

        if (k.texture < 0) {
            k.valid.clear();
            k.texture = textureFor(m, k);
            if (k.texture < 0)
                return;
        }

        auto& t = m.textures[k.texture];
        if (!t.fb || !t.fb->isAllocated() || t.fb->m_size != blurred->m_size || t.fb->m_drmFormat != blurred->m_drmFormat) {
            for (auto& o : m.kept) { // everything in it is gone
                if (o->texture == k.texture)
                    o->valid.clear();
            }
            if (!t.fb)
                t.fb = g_pHyprRenderer->createFB("pacer live blur cache");
            if (!t.fb || !t.fb->alloc(sc<int>(blurred->m_size.x), sc<int>(blurred->m_size.y), blurred->m_drmFormat)) {
                t.fb.reset();
                k.texture = -1;
                return;
            }
        }
        t.fb->setImageDescription(blurred->imageDescription());
        t.lastUse = Clock::now();

        Render::GL::CFramebufferBindingGuard guard{GL};
        GL->bindFramebuffer(GL_READ_FRAMEBUFFER, dynamicPointerCast<Render::GL::CGLFramebuffer>(blurred)->getFBID());
        GL->bindFramebuffer(GL_DRAW_FRAMEBUFFER, dynamicPointerCast<Render::GL::CGLFramebuffer>(t.fb)->getFBID());
        GL->disableScissor();
        region.forEachRect([](const auto& r) { glBlitFramebuffer(r.x1, r.y1, r.x2, r.y2, r.x1, r.y1, r.x2, r.y2, GL_COLOR_BUFFER_BIT, GL_NEAREST); });
        k.valid.add(region);
        k.owed.subtract(region);
        g_stats.copied++;
    }

    // Where a blur of `region` is worth keeping: everything it reads was drawn in this frame. The pass also draws a band
    // around what it shows, only for blurs to read, and the glass in that band is itself blurred from less than it needs.
    CRegion complete(const SMonitor& m, Render::CRenderContext& ctx, const CRegion& region, const CBox& monbox) {
        CRegion missing = CRegion{monbox}.subtract(ctx.m_data.damage).add(m.incomplete);
        if (!missing.empty())
            g_pHyprRenderer->expandBlurDamage(missing);
        return region.copy().intersect(monbox).subtract(missing);
    }

    void tidy(SMonitor& m) {
        const auto NOW = Clock::now();
        for (size_t t = 0; t < MAX_TEXTURES; t++) {
            auto& tex = m.textures[t];
            if (!tex.fb)
                continue;
            if (std::ranges::any_of(m.kept, [t](const auto& k) { return k->texture == sc<int>(t); }))
                tex.lastUse = NOW;
            else if (NOW - tex.lastUse > KEEP_UNUSED)
                tex.fb.reset();
        }
        if (g_commits.size() > 64)
            std::erase_if(g_commits, [](const auto& kv) { return kv.second->surface.expired(); });
    }

    // ---- hooks ----

    CRegion hkRender(Render::CRenderPass* self, Render::CRenderContext& ctx, const CRegion& damage) {
        const auto ORIGINAL = rc<FRender>(g_render->m_original);
        if (g_current || damage.empty()) // a nested pass (transformed window), or a frame that draws nothing
            return ORIGINAL(self, ctx, damage);

        const auto MON = ctx.m_data.pMonitor.lock();
        const char* WHY = g_active ? unusable(ctx, MON) : "off";
        if (WHY) {
            if (ctx.m_mode == Render::RENDER_MODE_NORMAL && MON) {
                if (const auto IT = g_monitors.find(MON.get()); IT != g_monitors.end())
                    forget(IT->second);
            }
            g_stats.bypassed++;
            g_stats.lastBypass = WHY;
            Backdrop::apply(self, ctx, MON, false);
            return ORIGINAL(self, ctx, damage);
        }

        std::vector<IPassElement*> elements;
        bool                       live = false, modifiers = false;
        for (auto& el : passElements(*self)) {
            elements.emplace_back(el.element.get());
            modifiers = modifiers || el.element->type() == EK_HINTS;
            live      = live || el.element->needsLiveBlur(ctx);
        }
        live = live && enabled();

        auto& m = g_monitors[MON.get()];
        if (m.mon.get() != MON.get()) {
            m     = {};
            m.mon = MON;
        }
        if (!live || modifiers) {
            forget(m);
            tidy(m);
            Backdrop::apply(self, ctx, MON, !modifiers);
            return ORIGINAL(self, ctx, damage);
        }

        g_stats.frames++;
        const CRegion DAMAGE = plan(m, ctx, MON, elements, damage);
        Backdrop::apply(self, ctx, MON, true);
        g_current = &m;
        try {
            CRegion out = ORIGINAL(self, ctx, DAMAGE);
            g_current   = nullptr;
            tidy(m);
            return out;
        } catch (...) {
            g_current = nullptr;
            forget(m);
            throw;
        }
    }

    // Where kept glass hides everything below it, monitor-local logical like the original's result.
    CRegion solidGlass(CSurfacePassElement* self) {
        static auto PIGNOREOPACITY = CConfigValue<Config::INTEGER>("decoration:blur:ignore_opacity");
        static auto PSHADERBLEND   = CConfigValue<Config::INTEGER>("render:use_shader_blur_blend");
        const auto& d              = self->m_data;
        if (g_current->preBlur || !d.pWindow || !d.surface || !d.texture || !d.blur || d.popup || d.surfaceCounter != 0 || d.fadeAlpha < 1.F || (d.discardMode & DISCARD_ALPHA) ||
            !d.clipBox.empty() || !*PIGNOREOPACITY || *PSHADERBLEND)
            return {};
        const auto SURF = Desktop::View::CWLSurface::fromResource(d.surface);
        const auto K    = keptFor(*g_current, d.surface.get());
        if (!K || !K->reuse || !SURF || SURF->m_overallOpacity < 1.F || SURF->m_hasBackgroundEffect || !SURF->m_visibleRegion.empty())
            return {};
        const auto FORMAT = g_current->textures[K->texture].fb->m_drmFormat;
        if (FORMAT != DRM_FORMAT_XRGB8888 && FORMAT != DRM_FORMAT_XBGR8888 && FORMAT != DRM_FORMAT_XRGB2101010 && FORMAT != DRM_FORMAT_XBGR2101010)
            return {};

        // One rectangle inside the rounded corners (a superellipse), so what is left below is drawn in few pieces.
        const double POWER  = std::max(d.roundingPower, 1.F);
        const double CORNER = d.dontRound ? 0 : std::max(d.rounding, 0) * (1 - std::pow(2, -1 / POWER));
        const double INSET  = std::ceil((CORNER + 2) / d.pMonitor->m_scale);
        const CBox   B      = self->getTexBox();
        const CBox   SOLID  = {std::ceil(B.x + INSET), std::ceil(B.y + INSET), std::floor(B.w - 2 * INSET - 1), std::floor(B.h - 2 * INSET - 1)};
        if (SOLID.w <= 0 || SOLID.h <= 0)
            return {};
        g_stats.solid++;
        return CRegion{SOLID};
    }

    CRegion hkOpaqueRegion(CSurfacePassElement* self, Render::CRenderContext& ctx) {
        CRegion out = rc<FOpaque>(g_opaque->m_original)(self, ctx);
#ifndef PACER_VERIFY_BLUR // Hyprland computes that glass again there: it needs what is below
        if (g_current && out.empty() && !ctx.m_data.renderingTransformedSource)
            out = solidGlass(self);
#endif
        return out;
    }

    bool hkNeedsLiveBlur(CSurfacePassElement* self, Render::CRenderContext& ctx) {
        if (g_current && self->m_data.surface && !self->m_data.popup && self->m_data.surfaceCounter == 0) {
#ifndef PACER_VERIFY_BLUR
            if (const auto* K = keptFor(*g_current, self->m_data.surface.get()); K && K->reuse)
                return false;
#endif
        }
        return rc<FNeedsLive>(g_needsLive->m_original)(self, ctx);
    }
}

bool BlurCache::init(std::string& err) {
    if (!PreBlur::hooked()) {
        err = "blurMainFramebuffer is not hooked";
        return false;
    }

    const struct {
        CFunctionHook** slot;
        const char*     fragment;
        const char*     demangled;
        void*           fn;
    } SPECS[] = {
        {&g_render, "CRenderPass6render", "Render::CRenderPass::render(Render::CRenderContext&, Hyprutils::Math::CRegion const&)", rc<void*>(&hkRender)},
        {&g_opaque, "CSurfacePassElement12opaqueRegion", "CSurfacePassElement::opaqueRegion(Render::CRenderContext&)", rc<void*>(&hkOpaqueRegion)},
        {&g_needsLive, "CSurfacePassElement13needsLiveBlur", "CSurfacePassElement::needsLiveBlur(Render::CRenderContext&)", rc<void*>(&hkNeedsLiveBlur)},
    };
    for (const auto& s : SPECS) {
        void* addr = findFunction(s.fragment, s.demangled, err);
        *s.slot    = addr ? HyprlandAPI::createFunctionHook(g_handle, addr, s.fn) : nullptr;
        if (!*s.slot || !(*s.slot)->hook()) {
            if (err.empty())
                err = std::format("could not hook {}", s.demangled);
            shutdown();
            return false;
        }
    }
    return true;
}

void BlurCache::shutdown() {
    for (auto* slot : {&g_opaque, &g_needsLive, &g_render}) {
        if (*slot)
            HyprlandAPI::removeFunctionHook(g_handle, *slot);
        *slot = nullptr;
    }
    for (auto& [p, m] : g_monitors)
        forget(m);
    if (g_pHyprRenderer && !g_monitors.empty() && g_pHyprRenderer->glBackend())
        g_pHyprRenderer->glBackend()->makeEGLCurrent();
    g_monitors.clear();
    g_commits.clear();
}

void BlurCache::reset() {
    std::erase_if(g_monitors, [](const auto& kv) { return kv.second.mon.expired(); });
    for (auto& [p, m] : g_monitors)
        forget(m);
}

void BlurCache::frameStarts(Monitor::CMonitor* mon) {
    if (const auto IT = g_monitors.find(mon); IT != g_monitors.end() && !IT->second.kept.empty())
        IT->second.fresh = mon->m_damage.getBufferDamage(1);
}

SP<Render::IFramebuffer> BlurCache::blur(Render::CRenderContext& ctx, const CRegion& damage, const std::function<SP<Render::IFramebuffer>(const CRegion&)>& original) {
    const auto SURFACE = ctx.m_data.surface.get();
    SKept*     k       = g_current && SURFACE && !ctx.m_data.renderingTransformedSource ? keptFor(*g_current, SURFACE) : nullptr;
    const CBox MONBOX  = {{}, ctx.m_data.pMonitor->m_transformedSize};
    if (!k) {
        if (g_current)
            g_current->incomplete.add(damage.copy().subtract(complete(*g_current, ctx, damage, MONBOX)));
        return original(damage);
    }

#ifdef PACER_VERIFY_BLUR
    sameFilters(ctx);
#endif
    if (k->reuse) {
        k->unused = 0;
        g_stats.reused++;
        g_stats.reusedPx += area(damage);
#ifdef PACER_VERIFY_BLUR
        const auto COMPUTED = original(damage);
        verify(COMPUTED, g_current->textures[k->texture].fb, damage.copy().intersect(ctx.m_data.finalDamage).intersect(k->box).intersect(k->valid));
        return COMPUTED;
#endif
        return g_current->textures[k->texture].fb;
    }

    const CRegion COMPLETE = complete(*g_current, ctx, damage.copy().intersect(k->box), MONBOX);
    if (k->settled && k->texture >= 0 && !k->valid.empty()) {
        const CRegion DRAWN = damage.copy().intersect(k->box).intersect(MONBOX);
        const CRegion STALE = DRAWN.copy().subtract(k->valid);
        if (STALE.empty()) {
            g_stats.reused++;
            g_stats.reusedPx += area(DRAWN);
            return g_current->textures[k->texture].fb;
        }
        if (area(STALE) < area(DRAWN) * 0.8) {
            const CRegion REGION  = STALE.copy().expand(2).intersect(MONBOX);
            const CRegion TRUSTED = STALE.copy().intersect(COMPLETE);
#ifdef PACER_VERIFY_BLUR
            const auto COMPUTED = original(damage);
            verify(COMPUTED, g_current->textures[k->texture].fb, DRAWN.copy().intersect(ctx.m_data.finalDamage).intersect(k->valid));
            sameFilters(ctx);
#endif
            if (const auto PART = original(REGION); PART && PART->getTexture()) {
                keep(*g_current, *k, PART, STALE);
                if (k->texture >= 0 && contains(k->valid, DRAWN)) {
                    k->valid.subtract(STALE).add(TRUSTED);
                    g_current->incomplete.add(STALE.copy().subtract(TRUSTED));
                    k->unused = 0;
                    g_stats.partial++;
                    g_stats.blurredPx += area(REGION);
                    g_stats.reusedPx += area(DRAWN) - area(STALE);
#ifdef PACER_VERIFY_BLUR
                    verify(COMPUTED, g_current->textures[k->texture].fb, TRUSTED);
#endif
                    return g_current->textures[k->texture].fb;
                }
            }
        }
    }

    // Something small keeps moving behind it, and most of its blur was never kept: draw the whole glass once, so that
    // from then on only the change has to be blurred.
    if (k->settled && k->moving && area(k->changed) < area(k->box) * 0.6 && area(k->valid.copy().add(k->changed)) < area(k->box) * 0.6 && Clock::now() - k->filled > FILL_EVERY) {
        k->filled = Clock::now();
        k->unused = 0;
        ctx.m_data.pMonitor->addDamage(k->box);
    }

    const auto BLURRED = original(damage);
    g_current->incomplete.add(damage.copy().subtract(COMPLETE));
    g_stats.blurred++;
    g_stats.blurredPx += area(damage);
    // finalDamage is where Hyprland itself trusts the result: beyond it the backdrop may be incomplete
    // behind an effect that keeps moving a copy is out of date before it can be used: wait until it rests
    if (k->settled && (!k->moving || k->unused++ < MAX_UNUSED))
        keep(*g_current, *k, BLURRED, COMPLETE.copy().intersect(ctx.m_data.finalDamage));
    return BLURRED;
}

bool BlurCache::hooked() {
    return g_render != nullptr;
}

bool BlurCache::on() {
    return enabled();
}

std::string BlurCache::status(bool json) {
    size_t textures = 0, kept = 0;
    double bytes = 0;
    for (const auto& [p, m] : g_monitors) {
        kept += m.kept.size();
        for (const auto& t : m.textures) {
            if (t.fb) {
                textures++;
                bytes += t.fb->m_size.x * t.fb->m_size.y * 4;
            }
        }
    }
    const char* STATE = g_render ? (enabled() ? "on" : "off") : "unavailable";
    if (json)
        return std::format(R"({{"state":"{}","frames":{},"reused":{},"renewed_in_part":{},"blurred":{},"copied":{},"solid":{},"bypassed":{},"owed":{},"paid":{},"reused_mpx":{:.1f},"blurred_mpx":{:.1f},"surfaces":{},"textures":{},"mib":{:.1f}}})",
                           STATE, g_stats.frames, g_stats.reused, g_stats.partial, g_stats.blurred, g_stats.copied, g_stats.solid, g_stats.bypassed, g_stats.owed, g_stats.paid, g_stats.reusedPx / 1e6, g_stats.blurredPx / 1e6, kept, textures,
                           bytes / 1048576);
#ifdef PACER_VERIFY_BLUR
    if (!json) {
        const auto V = std::exchange(g_verify, {});
        return std::format("live blur check: {} blurs, {} px compared, {} differ, {} by more than 1, worst {} (filters reset {})\n", V.compared, V.pixels, V.off, V.offByMore, V.worst, V.filters);
    }
#endif
    return std::format("live blur cache: {} (frames {}, blurs reused {} / renewed in part {} / computed {}, {:.0f} / {:.0f} Mpx, surfaces {}, textures {} = {:.1f} MiB, nothing drawn under {}, border turns left for later {} / caught up {}, bypassed {}: {})\n", STATE, g_stats.frames,
                       g_stats.reused, g_stats.partial, g_stats.blurred, g_stats.reusedPx / 1e6, g_stats.blurredPx / 1e6, kept, textures, bytes / 1048576, g_stats.solid, g_stats.owed, g_stats.paid, g_stats.bypassed, g_stats.lastBypass);
}
