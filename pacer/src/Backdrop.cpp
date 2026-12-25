// Kept backdrop (part of plugin:pacer:partial_preblur).
//
// Under shared glass, a mouse effect that changes D makes blurred pixels change in D + R (R = the blur radius), but
// blurring those reads what lies below the windows in D + 2R. On the screen that picture is covered by the windows
// of the last frame, so all of D + 2R had to be drawn again, from the wallpaper up to the last border: for a handful
// of petals, half the screen.
//
// While an effect runs, this file keeps the picture below the windows (background and bottom layers) in a texture of
// its own. A frame whose pre-blur is partial draws those layers there, in D only, and copies them to the screen where
// the screen is drawn. The blur reads the texture, and the screen needs D + R.
//
// The texture is exact as long as the blurFB is (PreBlur.cpp decides that, and falls back to Hyprland's full
// pre-blur for anything unusual). A full pre-blur drops it. It is made again on the second partial one after that, so
// a single change costs nothing extra.

#include "Pacer.hpp"
#include "PassElements.hpp"

#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/render/Context.hpp>
#include <hyprland/src/render/Framebuffer.hpp>
#include <hyprland/src/render/OpenGL.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/render/gl/GLFramebuffer.hpp>
#include <hyprland/src/render/pass/Pass.hpp>
#include <hyprland/src/protocols/core/Compositor.hpp>
#include <hyprland/src/render/pass/SurfacePassElement.hpp>

#include <GLES3/gl32.h>

#include <algorithm>
#include <unordered_map>

using namespace Pacer;
using namespace Hyprutils::Math;

namespace {
    struct SBackdrop {
        PHLMONITORREF            mon;
        SP<Render::IFramebuffer> fb;
        bool                     exact    = false; // shows what is below the windows now
        int                      partials = 0;     // partial pre-blurs since the last full one
        const IPassElement*      element  = nullptr; // this frame's partial pre-blur
        CRegion                  changed;          // what it is for
        bool                     current  = false; // brought up to date in this frame
    };
    std::unordered_map<Monitor::CMonitor*, SBackdrop> g_backdrops;

    struct SStats {
        uint64_t used = 0, made = 0, skipped = 0;
    } g_stats;

    void copy(const SP<Render::IFramebuffer>& from, const SP<Render::IFramebuffer>& to, const CRegion& region) {
        const auto                           GL = g_pHyprRenderer->glBackend();
        Render::GL::CFramebufferBindingGuard guard{GL};
        GL->bindFramebuffer(GL_READ_FRAMEBUFFER, dynamicPointerCast<Render::GL::CGLFramebuffer>(from)->getFBID());
        GL->bindFramebuffer(GL_DRAW_FRAMEBUFFER, dynamicPointerCast<Render::GL::CGLFramebuffer>(to)->getFBID());
        GL->disableScissor();
        region.forEachRect([](const auto& r) { glBlitFramebuffer(r.x1, r.y1, r.x2, r.y2, r.x1, r.y1, r.x2, r.y2, GL_COLOR_BUFFER_BIT, GL_NEAREST); });
    }

    // Stands for the layers below the windows in the pass.
    class CBackdropElement final : public IPassElement {
      public:
        explicit CBackdropElement(SP<Render::IFramebuffer> fb) : m_fb(std::move(fb)) {}
        std::vector<UP<IPassElement>> draw(Render::CRenderContext& ctx) override {
            copy(m_fb, ctx.m_data.currentFB, ctx.m_data.damage.copy().intersect(CBox{{}, m_fb->m_size}));
            return {};
        }
        bool needsLiveBlur(Render::CRenderContext&) override {
            return false;
        }
        bool needsPrecomputeBlur(Render::CRenderContext&) override {
            return false;
        }
        const char* passName() override {
            return "CPacerBackdrop";
        }
        ePassElementType type() override {
            return EK_CUSTOM;
        }

      private:
        SP<Render::IFramebuffer> m_fb;
    };

    // Layers of the background and bottom levels, whose changes PreBlur sees. Anything a plugin or an animation draws there: no.
    bool known(IPassElement* el) {
        if (el->type() == EK_CLEAR || el->type() == EK_RECT)
            return true;
        if (el->type() != EK_SURFACE)
            return false;
        const auto& d = sc<CSurfacePassElement*>(el)->m_data;
        return d.pLS && !d.popup && d.surface;
    }

    // An enlarged buffer is smoothed: a changed pixel shows up to one buffer pixel further out.
    double smoothing(IPassElement* el, double scale) {
        if (el->type() != EK_SURFACE)
            return 0;
        const auto& NOW    = sc<CSurfacePassElement*>(el)->m_data.surface->m_current;
        const auto  PIXELS = NOW.viewport.hasSource ? NOW.viewport.source.size() : NOW.bufferSize;
        const auto  BOX    = sc<CSurfacePassElement*>(el)->getTexBox();
        const auto  EACH   = PIXELS.x > 0 && PIXELS.y > 0 ? std::max(BOX.w * scale / PIXELS.x, BOX.h * scale / PIXELS.y) : 0;
        return EACH > 1 && EACH <= 16 ? std::ceil(EACH) + 1 : 0; // coarser: one color
    }

    bool fits(const SBackdrop& b, const SP<Render::IFramebuffer>& screen) {
        return b.fb && b.fb->isAllocated() && b.fb->m_size == screen->m_size && b.fb->m_drmFormat == screen->m_drmFormat;
    }

    SBackdrop* find(Monitor::CMonitor* mon) {
        const auto IT = g_backdrops.find(mon);
        return IT != g_backdrops.end() && IT->second.mon.get() == mon ? &IT->second : nullptr;
    }
}

bool Backdrop::ready(Monitor::CMonitor* mon) {
    const auto* B = find(mon);
    return B && B->exact && B->fb && B->fb->m_size == mon->m_transformedSize;
}

void Backdrop::queued(const PHLMONITOR& mon, const IPassElement* element, const CRegion& changed) {
    auto& b = g_backdrops[mon.get()];
    if (b.mon.get() != mon.get()) {
        b     = {};
        b.mon = mon;
    }
    if (b.element) // the last one was never drawn: whatever it was for is missing
        b.exact = false;
    b.partials++;
    b.element = element;
    b.changed = changed;
    b.current = false;
}

void Backdrop::forget(Monitor::CMonitor* mon) {
    g_backdrops.erase(mon);
}

void Backdrop::shutdown() {
    if (g_pHyprRenderer && !g_backdrops.empty() && g_pHyprRenderer->glBackend())
        g_pHyprRenderer->glBackend()->makeEGLCurrent();
    g_backdrops.clear();
}

void Backdrop::apply(Render::CRenderPass* pass, Render::CRenderContext& ctx, const PHLMONITOR& mon, bool usable) {
    auto* const B = find(mon.get());
    if (!B || !B->element)
        return;
    const auto*   ELEMENT = std::exchange(B->element, nullptr);
    const CRegion CHANGED = std::exchange(B->changed, {});
    const auto    SCREEN  = ctx.m_data.currentFB;
    auto&         all     = passElements(*pass);
    const auto    AT      = std::ranges::find_if(all, [&](const auto& e) { return e.element.get() == ELEMENT; });

    // a second picture beside the screen's own is being drawn (a screen share), or it is not drawn as it is shown
    if (!usable || !SCREEN || !SCREEN->getTexture() || SCREEN->getMirrorTexture() || SCREEN->m_size != mon->m_transformedSize || AT == all.end() || AT == all.begin() || !std::all_of(all.begin(), AT, [](const auto& e) { return known(e.element.get()); }) ||
        (!B->exact && B->partials < 2)) {
        B->exact = false;
        g_stats.skipped++;
        return;
    }

    if (!fits(*B, SCREEN)) {
        B->exact = false;
        B->fb    = g_pHyprRenderer->createFB("pacer backdrop");
        if (!B->fb || !B->fb->alloc(sc<int>(SCREEN->m_size.x), sc<int>(SCREEN->m_size.y), SCREEN->m_drmFormat)) {
            B->fb.reset();
            g_stats.skipped++;
            return;
        }
    }
    B->fb->setImageDescription(SCREEN->imageDescription());

    const CBox    WHOLE = {{}, mon->m_transformedSize};
    double        smooth = 0;
    for (auto it = all.begin(); it != AT; ++it)
        smooth = std::max(smooth, smoothing(it->element.get(), mon->m_scale));
    const CRegion TODO = B->exact ? CHANGED.copy().expand(1 + smooth).intersect(WHOLE) : CRegion{WHOLE};
    g_stats.made += !B->exact;
    {
        const CRegion SAVED = ctx.m_data.damage;
        auto          bound = g_pHyprRenderer->bindTempFB(ctx, B->fb);
        for (auto it = all.begin(); it != AT; ++it) {
            const auto BB = it->element->boundingBox(ctx);
            if (TODO.empty() || (BB && TODO.copy().intersect(BB->copy().scale(mon->m_scale).expand(2)).empty())) {
                it->element->discard(ctx);
                continue;
            }
            ctx.m_data.damage = TODO;
            g_pHyprRenderer->draw(ctx, it->element, TODO);
        }
        ctx.m_data.damage = SAVED;
    }
    B->exact   = true;
    B->current = true;
    g_stats.used++;

    all.erase(all.begin(), AT);
    pass->add(makeUnique<CBackdropElement>(B->fb));
    std::rotate(all.begin(), all.end() - 1, all.end());
}

SP<Render::IFramebuffer> Backdrop::source(Monitor::CMonitor* mon) {
    auto* const B = find(mon);
    return B && std::exchange(B->current, false) ? B->fb : nullptr;
}

std::string Backdrop::status() {
    size_t kept = 0;
    for (const auto& [p, b] : g_backdrops)
        kept += !!b.fb;
    return std::format("kept backdrop: frames {} (drawn whole {}), left out {}, kept now {}\n", g_stats.used, g_stats.made, g_stats.skipped, kept);
}
