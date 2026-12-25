// Partial pre-blur (plugin:pacer:partial_preblur, off by default).
//
// Stock Hyprland 0.57 (decoration:blur:new_optimizations) keeps a per-monitor "blurFB": the blurred
// background + bottom layers, sampled by every blurred window. Any commit of a background/bottom
// layer surface makes the whole monitor redraw and re-blur:
//   * CLayerSurface::onCommit damages the layer's whole geometry and sets m_blurFBDirty;
//   * CHyprGLRenderer::preRender (render.pre) sees m_blurFBDirty and damages the whole monitor;
//   * the CPreBlurElement it queues has requiresFullDamage() = true and blurs the whole monitor.
// For a fullscreen animated bottom layer (cursor-fluid) that is a full-monitor Kawase blur per frame.
//
// This module makes that partial when the only thing that changed below the windows is the
// buffer damage D of such a layer (monitor pixels), with R = the blur damage radius
// (IHyprRenderer::expandBlurDamage):
//   * the blurred result can only change inside D + R, so only D + R is re-blurred and written
//     into the blurFB; the rest of the blurFB is kept;
//   * computing the blur in D + R reads the freshly drawn background in D + 2R (the Kawase
//     provider expands its own working region by R), and everything composited over D + R must
//     be redrawn, so the monitor gets damage D + 2R (+ a few px) instead of everything.
//
// Hooks (each one calls the original unchanged unless every condition below holds):
//   1. CLayerSurface::onCommit: for an eligible commit (mapped background/bottom layer, no
//      layer-shell state change, unchanged geometry, plain monitor, blurFB clean or dirty only
//      from us) it filters the whole-geometry damageBox (hook 2) and records the damage the
//      surface itself reports (hook 3). Then it keeps m_blurFBDirty *false* ("hidden"), records D
//      as pending and damages D + 2R. Keeping the flag false is what lets us see any other
//      reason to re-blur: every other writer in Hyprland sets it to true, and we then fall back.
//   2. IHyprRenderer::damageBox: drops exactly the one call with the layer box during hook 1.
//   3. CMonitor::addDamage(const pixman_region32_t*): records the surface damage during hook 1 (it is
//      consumed when computed for dmabuf surfaces, so it cannot be recomputed afterwards).
//   4. CHyprGLRenderer::preRender: with pending D and the flag still false, set the flag (so
//      Hyprland decides about the pre-blur exactly as usual) and run it with hook 5 dropping its
//      damageMonitor() call. If the flag is already true, something else dirtied the blur: drop
//      our state, run stock.
//   5. IHyprRenderer::damageMonitor: only skipped for that monitor during hook 4.
//   6. IHyprRenderer::preBlurQueued(ctx): if Hyprland would queue its pre-blur in that frame,
//      queue CPartialPreBlurElement instead (a CPreBlurElement whose requiresFullDamage() is
//      false; the base's function is identical-code-folded with other `return true` members, so
//      it cannot be hooked itself).
//   7. IHyprRenderer::preBlurForCurrentMonitor: for that element, blur and write only D + R.
// While these come often, Backdrop.cpp keeps the picture below the windows, and D + R is all the monitor needs.
// Anything unusual (geometry/layer change, other blur invalidation, blurFB reallocated, pending
// damage over partial_preblur_max_pct of the monitor, transformed/mirrored/zoomed monitor,
// isolated scene renders, a frame that didn't run the pre-blur, config reload, monitor change)
// sets m_blurFBDirty = true and drops the state: Hyprland's own full path then runs.

#include "Pacer.hpp"

#include <hyprland/src/desktop/view/LayerSurface.hpp>
#include <hyprland/src/desktop/view/WLSurface.hpp>
#include <hyprland/src/event/EventBus.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/output/MonitorResources.hpp>
#include <hyprland/src/protocols/LayerShell.hpp>
#include <hyprland/src/protocols/core/Compositor.hpp>
#include <hyprland/src/render/Context.hpp>
#include <hyprland/src/render/Framebuffer.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/render/SceneResources.hpp>
#include <hyprland/src/render/pass/PreBlurElement.hpp>
#include <hyprland/src/state/MonitorState.hpp>
#include <hyprland/src/config/ConfigValue.hpp>

#include <algorithm>
#include <cmath>
#include <format>
#include <unordered_map>

using namespace Pacer;
using namespace Hyprutils::Math;

namespace {
    // Blur output region margin (px) on top of R, and extra damage margin on top of 2R. The damage
    // margin must cover the output margin plus rounding of fractional scales.
    constexpr double OUT_MARGIN    = 2.0;
    constexpr double DAMAGE_MARGIN = 4.0;

    // Same pass element as Hyprland's, but it doesn't force a full-monitor repaint.
    class CPartialPreBlurElement final : public CPreBlurElement {
      public:
        bool requiresFullDamage(Render::CRenderContext& ctx) override {
            return false;
        }
        const char* passName() override {
            return "CPartialPreBlurElement";
        }
    };

    using FOnCommit    = void (*)(Desktop::View::CLayerSurface*);
    using FDamageBox   = void (*)(Render::IHyprRenderer*, const CBox&, bool);
    using FAddDamage   = void (*)(Monitor::CMonitor*, const pixman_region32_t*);
    using FPreRender   = void (*)(void*, PHLMONITOR);
    using FDamageMon   = void (*)(Render::IHyprRenderer*, PHLMONITOR);
    using FQueued      = bool (*)(Render::IHyprRenderer*, Render::CRenderContext&);
    using FPreBlurCur  = void (*)(Render::IHyprRenderer*, Render::CRenderContext&, const CRegion&);
    using FBlurMain    = SP<Render::IFramebuffer> (*)(Render::IHyprRenderer*, Render::CRenderContext&, float, const CRegion&, const Render::SBlurContext&);

    struct SHooks {
        CFunctionHook* onCommit = nullptr;
        CFunctionHook* damageBox = nullptr;
        CFunctionHook* addDamage = nullptr;
        CFunctionHook* preRender = nullptr;
        CFunctionHook* damageMon = nullptr;
        CFunctionHook* queued    = nullptr;
        CFunctionHook* preBlur   = nullptr;
        CFunctionHook* blurMain  = nullptr;
    } h;

    struct SMonState {
        PHLMONITORREF mon;
        bool          ours    = false; // m_blurFBDirty is hidden by us: blurFB is exact outside pending + R
        CRegion       pending;         // union of D since the last pre-blur (monitor px)
        bool          armed   = false; // this frame: flag set by us in preRender
        bool          queued  = false; // this frame: our element was queued
        bool          tight   = false; // only D + R was damaged: the pre-blur must read the kept backdrop
        // blurFB identity when `ours` started (a reallocation sets the flag too, this is belt and braces)
        void*         fbTex   = nullptr;
        Vector2D      fbSize;
        // R (blur damage radius) and E (extra margin) the pending damage was sized with; a change
        // before the frame (runtime config) means the damage already added is too small
        double        radius  = -1;
        double        extra   = -1;
        bool          unread  = false; // the blurFB is stale: skipped while the glass blurs live and never reads it
    };
    std::unordered_map<Monitor::CMonitor*, SMonState> g_mons;

    // Layers whose one subsurface is reported through PreBlur::changed (the mouse effect, by hypr-outline).
    std::vector<PHLLSREF> g_reported;

    struct SStats {
        uint64_t commits = 0, eligible = 0, partialCommits = 0, emptyCommits = 0, fallbackCommits = 0;
        uint64_t foreignDirty = 0, tooLarge = 0, staleArm = 0, suppressedFull = 0, partialBlurs = 0, fullBlurs = 0, unusedArms = 0, failed = 0;
        uint64_t unreadBlurs = 0, reported = 0, above = 0, aboveCallback = 0;
        double   blurPx = 0, damagePx = 0;
        std::string lastFallback;
        std::unordered_map<std::string, uint64_t> skipped; // commits left to stock, by reason
    } g_stats;

    // set only while the original onCommit of an eligible commit runs
    struct SCommitScope {
        bool               active = false;
        CBox               box;
        bool               filtered = false;
        Monitor::CMonitor* mon      = nullptr;
        CRegion            recorded;
    } g_scope;

    Monitor::CMonitor* g_suppressDamageMonitor = nullptr; // only during an armed preRender call
    const CRegion*     g_blurRegion            = nullptr; // only during our partial preBlurForCurrentMonitor call

    // Extra margin E (px) on top of Hyprland's blur damage radius R. The dual Kawase kernel reaches
    // well beyond R (R = 2*size*(2^passes-1); the real support is about 6 texels * 2^level summed
    // over the down and up passes), with tiny weights out there. A change in D therefore still moves
    // blurred values by up to 1 level a bit beyond D + R, and a blur computed with only R of input
    // margin is off by up to 1 level at its edge. So: written P = D + R + E, computed on P + E
    // (reads P + E + R), monitor damage D + 2R + 2E.
    double blurRadius() {
        CRegion probe{CBox{0, 0, 1, 1}};
        g_pHyprRenderer->expandBlurDamage(probe, 1.F);
        return std::max(0.0, -sc<double>(probe.getExtents().x));
    }

    double extraMargin() {
        const int PCT = g_config.partialPreblurExtraPct ? sc<int>(g_config.partialPreblurExtraPct->value()) : 25;
        return std::ceil(blurRadius() * PCT / 100.0);
    }

    // review fix #5: R and E unchanged since pending started
    bool marginsUnchanged(const SMonState& s) {
        return s.radius == blurRadius() && s.extra == extraMargin();
    }

    // review fixes #1/#2: the partial path assumes the background/bottom layers are plain textures
    // drawn below the blurFB. Another blurred background/bottom layer samples the blurFB/background
    // outside our damage, and subsurfaces of such layers commit and damage through other paths.
    // Any of that on the monitor: stock.
    const char* monitorLayersUnsafe(Monitor::CMonitor* m, Desktop::View::CLayerSurface* self) {
        for (const auto LEVEL : {ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND, ZWLR_LAYER_SHELL_V1_LAYER_BOTTOM}) {
            for (const auto& ref : m->m_layerSurfaceLayers[LEVEL]) {
                const auto L = ref.lock();
                if (!L || !L->mapped())
                    continue;
                if (L.get() != self && L->shouldBlur())
                    return "other blurred background/bottom layer";
                const auto LS = L->m_layerSurface.lock();
                if (LS && LS->m_surface) {
                    for (const auto& sub : LS->m_surface->m_subsurfaces) {
                        if (sub && (LS->m_surface->m_subsurfaces.size() > 1 || std::ranges::none_of(g_reported, [&](const auto& r) { return r.get() == L.get(); })))
                            return "background/bottom layer has subsurfaces";
                    }
                }
            }
        }
        return nullptr;
    }

    bool enabled() {
        return g_active && g_config.partialPreblur && g_config.partialPreblur->value();
    }

    // Live glass (acrylic) blurs what is behind each window itself and never samples the blurFB. Hyprland still
    // blurs the whole wallpaper for it whenever a tiled window is see-through, so that work is left out.
    bool nobodyReadsPreBlur() {
        return BlurCache::on() && g_pHyprRenderer->blurProviderRequiresLiveBlur();
    }

    double area(const CRegion& r) {
        double a = 0;
        r.forEachRect([&a](const auto& b) { a += sc<double>(b.x2 - b.x1) * (b.y2 - b.y1); });
        return a;
    }

    CBox monitorBox(Monitor::CMonitor* m) {
        return CBox{{}, m->m_transformedSize};
    }

    // Hyprland's own blur settings, same lookups as preBlurQueued/preRender.
    bool blurWanted() {
        static auto PBLUR    = CConfigValue<Config::INTEGER>("decoration:blur:enabled");
        static auto PNEWOPTS = CConfigValue<Config::INTEGER>("decoration:blur:new_optimizations");
        return *PBLUR && *PNEWOPTS;
    }

    bool plainMonitor(Monitor::CMonitor* m) {
        return m && m->m_output && !m->isMirror() && m->m_mirrors.empty() && m->m_transform == WL_OUTPUT_TRANSFORM_NORMAL && m->m_cursorZoom &&
            m->m_cursorZoom->value() == 1.F;
    }

    bool fbIdentity(Monitor::CMonitor* m, void*& tex, Vector2D& size) {
        // resources() is a weak ref to a unique pointer: use it directly, lock() would abort
        const auto RES = m->resources();
        if (!RES || !RES->m_blurFB || !RES->m_blurFB->isAllocated())
            return false;
        const auto TEX = RES->m_blurFB->getTexture();
        if (!TEX)
            return false;
        tex  = TEX.get();
        size = RES->m_blurFB->m_size;
        return true;
    }

    // Drop our state. restore: the blurFB may be stale in pending + R, so mark it dirty for
    // Hyprland's full path (always safe: it only costs one full pre-blur).
    void drop(SMonState& s, bool restore, const char* why) {
        if (restore && s.ours) {
            if (const auto M = s.mon.lock())
                M->m_blurFBDirty = true;
        }
        if (why && s.ours)
            g_stats.lastFallback = why;
        s.ours  = false;
        s.tight = false;
        s.armed = false;
        s.queued = false;
        s.pending.clear();
        s.fbTex  = nullptr;
        s.radius = -1;
        s.extra  = -1;
    }

    SMonState* find(Monitor::CMonitor* m) {
        const auto IT = g_mons.find(m);
        if (IT == g_mons.end())
            return nullptr;
        if (IT->second.mon.expired()) {
            g_mons.erase(IT);
            return nullptr;
        }
        return &IT->second;
    }

    SMonState& get(const PHLMONITOR& m) {
        auto& s = g_mons[m.get()];
        if (s.mon.expired() || s.mon.get() != m.get()) {
            s     = {};
            s.mon = m;
        }
        return s;
    }

    bool animating(Desktop::View::CLayerSurface* ls) {
        return ls->positionAnimation()->isBeingAnimated() || ls->sizeAnimation()->isBeingAnimated() || ls->alpha().isBeingAnimated();
    }

    // damageBox/damageSurface reach every monitor
    bool insideMonitor(Desktop::View::CLayerSurface* ls, const PHLMONITOR& mon) {
        const CBox MONLOGICAL = mon->logicalBox();
        const CBox G          = ls->m_geometry;
        return G.x >= MONLOGICAL.x && G.y >= MONLOGICAL.y && G.x + G.width <= MONLOGICAL.x + MONLOGICAL.width && G.y + G.height <= MONLOGICAL.y + MONLOGICAL.height;
    }

    // more than a new buffer in this commit, or nullptr
    const char* moreThanBuffer(const SP<CLayerShellResource>& ls) {
        if (ls->m_current.committed != 0)
            return "layer-shell state changed";
        const auto& CUR = ls->m_surface->m_current;
        // (wl_surface.attach always sets the offset bit, so the offset is checked by value)
        if (CUR.updated.bits.transform || CUR.updated.bits.scale || CUR.updated.bits.viewport)
            return "surface transform/scale/viewport changed";
        if (CUR.offset.x != 0 || CUR.offset.y != 0)
            return "surface offset";
        return nullptr;
    }

    // The commit asked for a frame callback and changed nothing else, so nothing on screen can look different.
    // The shell sends these to keep an animation's clock running through frames that move less than a pixel.
    bool onlyFrameCallback(const SP<CLayerShellResource>& ls) {
        auto rest = ls->m_surface->m_current.updated;
        if (!rest.bits.frame)
            return false;
        rest.bits.frame = false;
        return rest.all == 0;
    }

    // what the layer and its monitor must be like for a partial pre-blur
    const char* unsuitable(Desktop::View::CLayerSurface* ls, const PHLMONITOR& mon) {
        if (!mon || !plainMonitor(mon.get()))
            return "monitor transformed/mirrored/zoomed";
        if (!blurWanted())
            return "blur off";
        if (ls->shouldBlur())
            return "layer is blurred itself";
        if (const char* WHY = monitorLayersUnsafe(mon.get(), ls))
            return WHY;
        if (animating(ls) || ls->alpha().getTotal() != 1.F)
            return "layer animating or translucent";
        if (!insideMonitor(ls, mon))
            return "layer not inside its monitor";
        return nullptr;
    }

    // pre-conditions for taking over one layer commit; any doubt -> stock
    const char* ineligible(Desktop::View::CLayerSurface* ls, const PHLMONITOR& mon) {
        if (!ls->mapped())
            return "unmapped";
        if (ls->m_layer != ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND && ls->m_layer != ZWLR_LAYER_SHELL_V1_LAYER_BOTTOM)
            return "not a background/bottom layer";
        const auto LS = ls->m_layerSurface.lock();
        if (!LS || !LS->m_surface)
            return "no layer resource";
        if (const char* WHY = moreThanBuffer(LS))
            return WHY;
        return unsuitable(ls, mon);
    }

    bool sameBox(const CBox& a, const CBox& b) {
        return a.x == b.x && a.y == b.y && a.width == b.width && a.height == b.height;
    }

    // D plus everything that must be redrawn to blur it again. tight: the blur reads the kept backdrop, not the screen
    CRegion around(const PHLMONITOR& mon, const CRegion& d, bool tight) {
        CRegion out = d.copy();
        if (nobodyReadsPreBlur()) // the render pass widens this around every glass that blurs live
            return out;
        if (tight) {
            g_pHyprRenderer->expandBlurDamage(out, 1.F);
            return out.expand(DAMAGE_MARGIN + extraMargin()).intersect(monitorBox(mon.get()));
        }
        g_pHyprRenderer->expandBlurDamage(out, 2.F);
        return out.expand(DAMAGE_MARGIN + 2 * extraMargin()).intersect(monitorBox(mon.get()));
    }

    bool tooLarge(const SMonState& s, const PHLMONITOR& mon, const CRegion& d) {
        const double MONPX = mon->m_transformedSize.x * mon->m_transformedSize.y;
        const int    PCT   = g_config.partialPreblurMaxPct ? sc<int>(g_config.partialPreblurMaxPct->value()) : 90;
        const bool   LARGE = area(around(mon, s.pending.copy().add(d), BlurCache::hooked())) > MONPX * PCT / 100.0;
        g_stats.tooLarge += LARGE;
        return LARGE;
    }

    // D changed below the windows: owed to the blurFB from now on
    void note(SMonState& s, const PHLMONITOR& mon, const CRegion& d, void* tex, const Vector2D& fbSize) {
        if (!s.ours) {
            s.ours   = true;
            s.fbTex  = tex;
            s.fbSize = fbSize;
            s.radius = blurRadius();
            s.extra  = extraMargin();
        }
        const bool TIGHT = Backdrop::ready(mon.get());
        s.tight          = s.tight || TIGHT;
        s.pending.add(d);
        mon->addDamage(around(mon, d, TIGHT));
    }

    // ---- hooks ----

    // Bars, panels and a pet above the windows: no pre-blur depends on them, but Hyprland still redraws the whole
    // layer for every commit. Let only the damage the client reported through (hook 3 sees it), or the whole box
    // as before when anything but the buffer changed.
    void commitAbove(Desktop::View::CLayerSurface* ls, const PHLMONITOR& mon) {
        const auto ORIGINAL = rc<FOnCommit>(h.onCommit->m_original);
        const auto LS       = ls->m_layerSurface.lock();
        if (!ls->mapped() || !LS || !LS->m_surface || moreThanBuffer(LS) || !LS->m_surface->m_subsurfaces.empty() || !mon || !plainMonitor(mon.get()) ||
            animating(ls) || !insideMonitor(ls, mon)) {
            ORIGINAL(ls);
            return;
        }
        const CBox     OLDGEOM  = ls->m_geometry;
        const uint32_t OLDLAYER = ls->m_layer;
        const bool     CALLBACK = onlyFrameCallback(LS);
        g_scope                 = {.active = true, .box = OLDGEOM, .filtered = false, .mon = mon.get(), .recorded = {}};
        try {
            ORIGINAL(ls);
        } catch (...) {
            g_scope = {};
            throw;
        }
        const bool FILTERED = g_scope.filtered;
        CRegion    changed  = std::move(g_scope.recorded);
        g_scope             = {};
        const bool MOVED    = !ls->mapped() || ls->m_layer != OLDLAYER || !sameBox(ls->m_geometry, OLDGEOM) || ls->m_monitor.get() != mon.get();
        // Hyprland has already scheduled the frame that answers the callback. A frame without damage sends frame
        // events only to layers that take input and are not hidden, with no solitary client; any other gets the box.
        const bool ANSWERED = ls->acceptsInput() && ls->alphaNonZero() && !mon->m_solitaryClient;
        if (FILTERED && CALLBACK && changed.empty() && !MOVED && ANSWERED)
            g_stats.aboveCallback++;
        else if (FILTERED && (changed.empty() || MOVED))
            g_pHyprRenderer->damageBox(OLDGEOM);
        else if (FILTERED) {
            // an enlarged buffer is smoothed: its pixels show up to one buffer pixel outside the reported box
            const auto&  CUR   = LS->m_surface->m_current;
            const double PIXEL = CUR.bufferSize.x > 0 && CUR.bufferSize.y > 0 ? std::max(CUR.size.x / CUR.bufferSize.x, CUR.size.y / CUR.bufferSize.y) * mon->m_scale : mon->m_scale;
            mon->addDamage(changed.expand(std::ceil(std::max(PIXEL, 1.0)) + 1).intersect(monitorBox(mon.get())));
            g_stats.above++;
        }
    }

    void hkOnCommit(Desktop::View::CLayerSurface* ls) {
        const auto ORIGINAL = rc<FOnCommit>(h.onCommit->m_original);
        if (!enabled() || g_scope.active || !ls) {
            ORIGINAL(ls);
            return;
        }

        const PHLMONITOR MON = ls->m_monitor.lock();
        if (ls->m_layer == ZWLR_LAYER_SHELL_V1_LAYER_TOP || ls->m_layer == ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY || !blurWanted()) {
            commitAbove(ls, MON);
            return;
        }

        g_stats.commits++;
        if (const char* WHY = ineligible(ls, MON)) {
            g_stats.skipped[WHY]++;
            ORIGINAL(ls);
            return;
        }

        auto& s = get(MON);
        if (s.armed) { // a frame was armed but never finished: don't trust anything
            g_stats.staleArm++;
            drop(s, true, "stale arm");
            ORIGINAL(ls);
            return;
        }

        if (MON->m_blurFBDirty) { // dirty for another reason (or never blurred yet): stock
            g_stats.skipped["blur already dirty"]++;
            if (s.ours) {
                g_stats.foreignDirty++;
                drop(s, true, "blur dirtied elsewhere");
            }
            ORIGINAL(ls);
            return;
        }

        void*    tex = nullptr;
        Vector2D fbSize;
        if (!fbIdentity(MON.get(), tex, fbSize) || fbSize != MON->m_transformedSize || (s.ours && (tex != s.fbTex || fbSize != s.fbSize))) {
            g_stats.skipped["blurFB changed/unallocated"]++;
            drop(s, true, "blurFB changed");
            ORIGINAL(ls);
            return;
        }

        g_stats.eligible++;
        const CBox     OLDGEOM  = ls->m_geometry;
        const uint32_t OLDLAYER = ls->m_layer;

        g_scope = {.active = true, .box = OLDGEOM, .filtered = false, .mon = MON.get(), .recorded = {}};
        try {
            ORIGINAL(ls);
        } catch (...) {
            g_scope = {};
            throw;
        }
        const bool FILTERED = g_scope.filtered;
        // review fix #3: a new buffer with no recorded damage is not "nothing changed"
        bool       newBuffer = false;
        if (const auto LSR = ls->m_layerSurface.lock(); LSR && LSR->m_surface)
            newBuffer = LSR->m_surface->m_current.updated.bits.buffer;
        CRegion    D        = g_scope.recorded.copy().intersect(monitorBox(MON.get()));
        g_scope             = {};

        const char* why = nullptr;
        if (!FILTERED)
            why = "layer box damage not seen";
        else if (!ls->mapped() || ls->m_layer != OLDLAYER || !sameBox(ls->m_geometry, OLDGEOM) || ls->m_monitor.get() != MON.get())
            why = "layer changed during commit";
        else if (D.empty() && newBuffer)
            why = "new buffer without damage";
        else if (s.ours && !marginsUnchanged(s))
            why = "blur radius/margin changed";

        if (!why && !D.empty() && tooLarge(s, MON, D))
            why = "damage too large";

        if (why) {
            // stock behavior: the whole layer box, the flag stays dirty (set by the original)
            if (FILTERED)
                g_pHyprRenderer->damageBox(OLDGEOM);
            g_stats.fallbackCommits++;
            const bool WASOURS = s.ours;
            drop(s, true, why);
            if (!WASOURS)
                g_stats.lastFallback = why;
            MON->m_blurFBDirty = true;
            return;
        }

        if (D.empty()) {
            // nothing below the windows changed (e.g. a frame-callback-only commit): blurFB stays exact
            g_stats.emptyCommits++;
            MON->m_blurFBDirty = false;
            return;
        }

        MON->m_blurFBDirty = false; // hidden until preRender (see the header)
        note(s, MON, D, tex, fbSize);
        g_stats.partialCommits++;
    }

    void hkDamageBox(Render::IHyprRenderer* self, const CBox& box, bool skipFrameSchedule) {
        if (g_scope.active && !g_scope.filtered && !skipFrameSchedule && sameBox(box, g_scope.box)) {
            g_scope.filtered = true;
            return;
        }
        rc<FDamageBox>(h.damageBox->m_original)(self, box, skipFrameSchedule);
    }

    // The CRegion overload is `endbr64; jmp <this one>` (a tail call the hook system can't relocate),
    // so the pixman overload is hooked; damageSurface reaches it through the CRegion one.
    void hkAddDamage(Monitor::CMonitor* self, const pixman_region32_t* rg) {
        if (g_scope.active && self == g_scope.mon && rg)
            g_scope.recorded.add(CRegion{rg});
        rc<FAddDamage>(h.addDamage->m_original)(self, rg);
    }

    void preRender(void* self, PHLMONITOR mon) {
        const auto ORIGINAL = rc<FPreRender>(h.preRender->m_original);
        SMonState* s        = mon ? find(mon.get()) : nullptr;
        if (s && s->unread && !nobodyReadsPreBlur()) { // the glass reads the blurFB again: rebuild it whole
            s->unread          = false;
            mon->m_blurFBDirty = true;
        }
        if (!s || !s->ours) {
            ORIGINAL(self, mon);
            return;
        }

        if (!enabled()) {
            drop(*s, true, "disabled");
            ORIGINAL(self, mon);
            return;
        }

        if (s->armed) {
            g_stats.staleArm++;
            drop(*s, true, "stale arm");
            ORIGINAL(self, mon);
            return;
        }

        (void)mon->resources(); // what the original does first: resource changes may set the flag

        void*    tex = nullptr;
        Vector2D fbSize;
        if (mon->m_blurFBDirty || s->pending.empty() || !plainMonitor(mon.get()) || !blurWanted() || !fbIdentity(mon.get(), tex, fbSize) || tex != s->fbTex ||
            fbSize != s->fbSize) {
            if (mon->m_blurFBDirty)
                g_stats.foreignDirty++;
            drop(*s, true, mon->m_blurFBDirty ? "blur dirtied elsewhere" : "state changed before frame");
            ORIGINAL(self, mon);
            return;
        }
        const char* unsafe = monitorLayersUnsafe(mon.get(), nullptr);
        if (!unsafe && !marginsUnchanged(*s))
            unsafe = "blur radius/margin changed";
        if (!unsafe && s->tight && !Backdrop::ready(mon.get()))
            unsafe = "kept backdrop lost";
        if (unsafe) { // review fixes #1/#2/#5, checked again right before arming
            g_stats.skipped[std::string{"prerender: "} + unsafe]++;
            drop(*s, true, unsafe);
            ORIGINAL(self, mon);
            return;
        }

        mon->m_blurFBDirty      = true;
        s->armed                = true;
        s->queued               = false;
        g_suppressDamageMonitor = mon.get();
        try {
            ORIGINAL(self, mon);
        } catch (...) {
            g_suppressDamageMonitor = nullptr;
            throw;
        }
        g_suppressDamageMonitor = nullptr;
    }

    void hkPreRender(void* self, PHLMONITOR mon) {
        preRender(self, mon);
        if (mon)
            BlurCache::frameStarts(mon.get());
    }

    void hkDamageMonitor(Render::IHyprRenderer* self, PHLMONITOR mon) {
        if (g_suppressDamageMonitor && mon && mon.get() == g_suppressDamageMonitor) {
            g_stats.suppressedFull++;
            return;
        }
        rc<FDamageMon>(h.damageMon->m_original)(self, mon);
    }

    bool normalMonitorRender(Render::CRenderContext& ctx) {
        return ctx.m_mode == Render::RENDER_MODE_NORMAL && !ctx.readOnlyEffects();
    }

    bool hkPreBlurQueued(Render::IHyprRenderer* self, Render::CRenderContext& ctx) {
        const bool QUEUED = rc<FQueued>(h.queued->m_original)(self, ctx);
        if (!QUEUED || !normalMonitorRender(ctx))
            return QUEUED;

        const auto MON = ctx.m_data.pMonitor.lock();
        SMonState* s   = MON ? find(MON.get()) : nullptr;

        // an opaque layer covers the whole monitor: nothing that samples the blur is drawn this
        // frame. Leave the blur dirty (and drop partial state) so the first uncovered frame does
        // Hyprland's full re-blur.
        if (MON && Covered::isCovered(MON.get())) {
            if (s)
                drop(*s, true, "covered monitor");
            MON->m_blurFBDirty = true;
            Covered::noteSkippedBlur();
            Backdrop::forget(MON.get());
            return false;
        }
        if (MON && nobodyReadsPreBlur()) {
            auto& state = get(MON);
            drop(state, false, nullptr);
            state.unread       = true;
            MON->m_blurFBDirty = false;
            g_stats.unreadBlurs++;
            Backdrop::forget(MON.get());
            return false;
        }
        if (!s || !s->ours || !s->armed || s->queued) // a second pre-blur in one frame: Hyprland's (full) one
            return QUEUED;

        auto element = makeUnique<CPartialPreBlurElement>();
        Backdrop::queued(MON, element.get(), s->pending);
        Render::IHyprRenderer::addPassElement(ctx, std::move(element));
        s->queued = true;
        return false;
    }

    void hkPreBlurForCurrentMonitor(Render::IHyprRenderer* self, Render::CRenderContext& ctx, const CRegion& fakeDamage) {
        const auto ORIGINAL = rc<FPreBlurCur>(h.preBlur->m_original);
        const auto MON      = ctx.m_data.pMonitor.lock();
        SMonState* s        = MON && normalMonitorRender(ctx) ? find(MON.get()) : nullptr;

        if (!s || !s->ours || !s->armed || !s->queued) {
            ORIGINAL(self, ctx, fakeDamage);
            if (MON && normalMonitorRender(ctx)) {
                g_stats.fullBlurs++;
                Backdrop::forget(MON.get());
                if (s && !MON->m_blurFBDirty)
                    drop(*s, false, nullptr); // a full pre-blur covers everything pending
            }
            return;
        }

        const double E   = extraMargin();
        CRegion      out = s->pending.copy();
        g_pHyprRenderer->expandBlurDamage(out, 1.F);
        out.expand(OUT_MARGIN + E).intersect(monitorBox(MON.get()));
        const auto SOURCE = Backdrop::source(MON.get());
        if (out.empty() || !marginsUnchanged(*s) || (s->tight && !SOURCE)) {
            // review fix #4: this frame's damage is partial, so a full blur here would update the
            // blurFB everywhere while only part of the screen is repainted. Leave the blurFB alone,
            // hand back to stock (flag dirty) and make sure a next frame runs the full path.
            drop(*s, true, out.empty() ? "empty blur region" : s->tight && !SOURCE ? "kept backdrop not usable" : "blur radius/margin changed");
            MON->m_blurFBDirty = true;
            MON->scheduleFrame();
            return;
        }

        // blurred over out + E (hook 8), written only in `out`: the clear inside scissors to
        // ctx.m_data.damage, the copy uses the region passed
        const CRegion BLURREGION = out.copy().expand(E).intersect(monitorBox(MON.get()));
        const CRegion SAVED      = ctx.m_data.damage;
        ctx.m_data.damage        = out;
        g_blurRegion             = &BLURREGION;
        try {
            if (SOURCE) {
                const auto BOUND = g_pHyprRenderer->bindTempFB(ctx, SOURCE);
                ORIGINAL(self, ctx, out);
            } else
                ORIGINAL(self, ctx, out);
        } catch (...) {
            g_blurRegion      = nullptr;
            ctx.m_data.damage = SAVED;
            drop(*s, true, "exception");
            throw;
        }
        g_blurRegion      = nullptr;
        ctx.m_data.damage = SAVED;

        if (MON->m_blurFBDirty) { // the original bailed out (no blurred texture / no blurFB)
            g_stats.failed++;
            drop(*s, true, "partial pre-blur failed");
            return;
        }

        g_stats.partialBlurs++;
        g_stats.blurPx += area(out);
        drop(*s, false, nullptr);
    }

    // 8. IHyprRenderer::blurMainFramebuffer: only the first call inside our partial
    //    preBlurForCurrentMonitor gets the larger blur region.
    SP<Render::IFramebuffer> hkBlurMain(Render::IHyprRenderer* self, Render::CRenderContext& ctx, float strength, const CRegion& damage, const Render::SBlurContext& context) {
        const auto ORIGINAL = rc<FBlurMain>(h.blurMain->m_original);
        if (!g_blurRegion)
            return BlurCache::blur(ctx, damage, [&](const CRegion& region) { return ORIGINAL(self, ctx, strength, region, context); });
        const CRegion* REGION = g_blurRegion;
        g_blurRegion          = nullptr;
        return ORIGINAL(self, ctx, strength, *REGION, context);
    }

    CFunctionHook* install(const char* fragment, const char* demangled, void* fn, std::string& err) {
        void* addr = findFunction(fragment, demangled, err);
        if (!addr)
            return nullptr;
        auto hook = HyprlandAPI::createFunctionHook(g_handle, addr, fn);
        if (!hook || !hook->hook()) {
            if (hook)
                HyprlandAPI::removeFunctionHook(g_handle, hook);
            err = std::format("could not hook {}", demangled);
            return nullptr;
        }
        return hook;
    }
}

bool PreBlur::init(std::string& err) {
    struct SSpec {
        CFunctionHook** slot;
        const char*     fragment;
        const char*     demangled;
        void*           fn;
    };
    // The order matters for teardown only; all are installed or none.
    const SSpec SPECS[] = {
        {&h.addDamage, "addDamage", "Monitor::CMonitor::addDamage(pixman_region32 const*)", rc<void*>(&hkAddDamage)},
        {&h.damageBox, "damageBox", "Render::IHyprRenderer::damageBox(Hyprutils::Math::CBox const&, bool)", rc<void*>(&hkDamageBox)},
        {&h.damageMon, "damageMonitor", "Render::IHyprRenderer::damageMonitor(Hyprutils::Memory::CSharedPointer<Monitor::CMonitor>)", rc<void*>(&hkDamageMonitor)},
        {&h.queued, "preBlurQueued", "Render::IHyprRenderer::preBlurQueued(Render::CRenderContext&)", rc<void*>(&hkPreBlurQueued)},
        {&h.preBlur, "preBlurForCurrentMonitor", "Render::IHyprRenderer::preBlurForCurrentMonitor(Render::CRenderContext&, Hyprutils::Math::CRegion const&)",
         rc<void*>(&hkPreBlurForCurrentMonitor)},
        {&h.blurMain, "blurMainFramebuffer",
         "Render::IHyprRenderer::blurMainFramebuffer(Render::CRenderContext&, float, Hyprutils::Math::CRegion const&, Render::SBlurContext const&)", rc<void*>(&hkBlurMain)},
        {&h.preRender, "preRender", "Render::GL::CHyprGLRenderer::preRender(Hyprutils::Memory::CSharedPointer<Monitor::CMonitor>)", rc<void*>(&hkPreRender)},
        {&h.onCommit, "onCommit", "Desktop::View::CLayerSurface::onCommit()", rc<void*>(&hkOnCommit)},
    };
    for (const auto& spec : SPECS) {
        *spec.slot = install(spec.fragment, spec.demangled, spec.fn, err);
        if (!*spec.slot) {
            shutdown();
            return false;
        }
    }
    return true;
}

void PreBlur::shutdown() {
    Backdrop::shutdown();
    // first hand every monitor back to Hyprland's full path (the blurFB may be stale in pending + R)
    for (auto& [ptr, s] : g_mons) {
        if (s.ours || s.unread) {
            if (const auto M = s.mon.lock()) {
                M->m_blurFBDirty = true;
                M->scheduleFrame();
            }
        }
    }
    g_mons.clear();
    g_reported.clear();
    g_scope                 = {};
    g_suppressDamageMonitor = nullptr;
    g_blurRegion            = nullptr;

    for (CFunctionHook** slot : {&h.onCommit, &h.preRender, &h.blurMain, &h.preBlur, &h.queued, &h.damageMon, &h.damageBox, &h.addDamage}) {
        if (*slot) {
            HyprlandAPI::removeFunctionHook(g_handle, *slot);
            *slot = nullptr;
        }
    }
}

bool PreBlur::hooked() {
    return h.blurMain != nullptr;
}

bool PreBlur::changed(const void* layer, const CRegion& region) {
    std::erase_if(g_reported, [](const auto& r) { return r.expired(); });
    PHLLS ls;
    for (const auto& m : State::monitorState()->monitors()) {
        for (const auto LEVEL : {ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND, ZWLR_LAYER_SHELL_V1_LAYER_BOTTOM}) {
            for (const auto& ref : m->m_layerSurfaceLayers[LEVEL]) {
                if (ref.get() == layer)
                    ls = ref.lock();
            }
        }
    }
    const auto MON = ls ? ls->m_monitor.lock() : nullptr;
    if (!MON || !enabled() || g_scope.active || !ls->mapped())
        return false;
    if (std::ranges::none_of(g_reported, [&](const auto& r) { return r.get() == ls.get(); }))
        g_reported.emplace_back(ls);

    auto&         s = get(MON);
    void*         tex = nullptr;
    Vector2D      fbSize;
    const CRegion D = region.copy().intersect(monitorBox(MON.get()));
    if (D.empty() || s.armed || MON->m_blurFBDirty || unsuitable(ls.get(), MON) || !fbIdentity(MON.get(), tex, fbSize) || fbSize != MON->m_transformedSize ||
        (s.ours && (tex != s.fbTex || fbSize != s.fbSize || !marginsUnchanged(s))) || tooLarge(s, MON, D))
        return false;
    note(s, MON, D, tex, fbSize);
    g_stats.reported++;
    return true;
}

void PreBlur::forgetReported() {
    g_reported.clear();
}

void PreBlur::reset() {
    Backdrop::shutdown();
    for (auto& [ptr, s] : g_mons)
        drop(s, true, "reset");
    std::erase_if(g_mons, [](const auto& kv) { return kv.second.mon.expired(); });
}

void PreBlur::onRenderPost(PHLMONITOR mon) {
    SMonState* s = mon ? find(mon.get()) : nullptr;
    if (!s || !s->armed)
        return;
    // armed but the pre-blur didn't run (nothing needed it): the flag is true, Hyprland's own path
    // takes over from here
    g_stats.unusedArms++;
    drop(*s, true, "pre-blur not run in armed frame");
}

void PreBlur::refreshAll() {
    for (const auto& m : State::monitorState()->monitors()) {
        if (!m)
            continue;
        if (SMonState* s = find(m.get()))
            drop(*s, true, "refresh");
        Backdrop::forget(m.get());
        m->m_blurFBDirty = true;
        g_pHyprRenderer->damageMonitor(m);
    }
}

std::string PreBlur::status(bool json) {
    const bool HOOKED = h.onCommit != nullptr;
    const bool ON     = HOOKED && g_config.partialPreblur && g_config.partialPreblur->value();
    size_t     ours   = 0;
    for (const auto& [p, s] : g_mons)
        ours += s.ours;
    const auto& st = g_stats;
    std::string skipped;
    for (const auto& [why, n] : st.skipped)
        skipped += std::format("{}{}\"{}\":{}", json ? "" : "", skipped.empty() ? "" : ",", why, n);
    if (json)
        return std::format(
            R"({{"hooked":{},"enabled":{},"commits":{},"eligible":{},"partial_commits":{},"empty_commits":{},"fallback_commits":{},"too_large":{},"foreign_dirty":{},"stale_arm":{},"suppressed_full_damage":{},"reported":{},"partial_blurs":{},"full_blurs":{},"unread_blurs_skipped":{},"unused_arms":{},"failed":{},"partial_blur_mpx":{:.1f},"pending_monitors":{},"last_fallback":"{}","skipped":{{{}}}}})",
            HOOKED, ON, st.commits, st.eligible, st.partialCommits, st.emptyCommits, st.fallbackCommits, st.tooLarge, st.foreignDirty, st.staleArm, st.suppressedFull,
            st.reported, st.partialBlurs, st.fullBlurs, st.unreadBlurs, st.unusedArms, st.failed, st.blurPx / 1e6, ours, st.lastFallback, skipped);
    return std::format("partial pre-blur: {} (layer commits {}, eligible {}, partial {}, empty {}, fallback {} [too large {}], foreign dirty {}, stale {}, "
                       "reported {}, pre-blurs partial {} / full {} / left out for live glass {}, unused arms {}, failed {}, last fallback: {}; skipped: {}; layers above the windows redrawn only where they changed {}, callback-only commits left undrawn {})\n",
                       HOOKED ? (ON ? "on" : "off") : "unavailable", st.commits, st.eligible, st.partialCommits, st.emptyCommits, st.fallbackCommits, st.tooLarge,
                       st.foreignDirty, st.staleArm, st.reported, st.partialBlurs, st.fullBlurs, st.unreadBlurs, st.unusedArms, st.failed, st.lastFallback.empty() ? "-" : st.lastFallback,
                       skipped.empty() ? "-" : skipped, st.above, st.aboveCallback);
}
