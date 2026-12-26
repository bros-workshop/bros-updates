#include "open_manager.hpp"
#include "pacing.hpp"
#include "config.hpp"
#include "fx.hpp"
#include "gl_state.hpp"
#include "pour.hpp"
#include "select.hpp"
#include "../effect/Silk.hpp"
#include "../effect/Pour.hpp"

#include <hyprland/src/debug/log/Logger.hpp>
#include <hyprland/src/desktop/state/WindowState.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>
#include <hyprland/src/desktop/view/window/WindowEffectsController.hpp>
#include <hyprland/src/desktop/view/window/WindowMetadata.hpp>
#include <hyprland/src/desktop/view/window/WindowPresentation.hpp>
#include <hyprland/src/managers/fullscreen/FullscreenController.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/pointer/PointerManager.hpp>
#include <hyprland/src/render/OpenGL.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/render/pass/ClearPassElement.hpp>
#include <hyprland/src/render/transformer/TransformerList.hpp>
#include <hyprland/src/workspace/HLWorkspace.hpp>

#include <algorithm>
#include <cmath>
#include <format>
#include <random>

DRIP_NS_BEGIN

    COpenManager* g_open = nullptr;

    using Clock = std::chrono::steady_clock;

    // ------------------------------------------------------------------------------------ transformer

    CDripTransformer::CDripTransformer(PHLWINDOWREF window, drip::Kind kind, float duration, float seed) :
        m_window(std::move(window)), m_kind(kind), m_duration(std::max(duration, 0.05F)), m_seed(seed), m_start(Clock::now()) {
        if (g_open)
            g_open->add(this);
    }

    CDripTransformer::~CDripTransformer() {
        if (g_open)
            g_open->remove(this);
    }

    float CDripTransformer::progress(Clock::time_point now) const {
        if (const float HOLD = config::debugHold(); HOLD >= 0.F)
            return HOLD; // tests: frozen, never finishes
        return std::max(0.F, std::chrono::duration<float>(now - m_start).count() / m_duration);
    }

    int CDripTransformer::priority() const {
        return -1000; // first in the chain: the effect works on the raw window (wobble etc. come after)
    }

    bool CDripTransformer::active() const {
        // frame-stable: only sweep() (render.pre / timer, never mid-frame) flips m_live
        return m_live && isActive();
    }

    bool CDripTransformer::blocksDirectScanout() const {
        return active();
    }

    // The box and everything the effect may draw around it, logical px. `box` is the window with its decorations.
    CBox CDripTransformer::withMargins(const CBox& box) const {
        float m[4];
        drip::effectMargins(m_kind, box.w, box.h, 1.F, m); // logical px (scale 1)
        if (m_point) { // and the point the silk comes from
            const float ROOM = 110.F;
            m[0] = std::max(m[0], ROOM - (float)m_point->x);
            m[1] = std::max(m[1], ROOM - (float)m_point->y);
            m[2] = std::max(m[2], ROOM + (float)(m_point->x - box.w));
            m[3] = std::max(m[3], ROOM + (float)(m_point->y - box.h));
        }
        return CBox{box.x - m[0], box.y - m[1], box.w + m[0] + m[2], box.h + m[1] + m[3]};
    }

    CBox CDripTransformer::transformedExtents(const CBox& currentBox) const {
        return m_live ? withMargins(currentBox) : currentBox;
    }

    CBox CDripTransformer::sourceBoxForOutput(const CBox& outputBox, const CBox& inputBox) const {
        return inputBox; // every output pixel may depend on any window pixel (stars land anywhere)
    }

    CBox CDripTransformer::extentsGlobal() const {
        const auto W = m_window.lock();
        if (!W)
            return {};
        CBox       box = W->getFullWindowBoundingBox();
        const auto WS  = W->m_workspace;
        if (WS && WS->m_renderOffset && WS->m_renderOffset->isBeingAnimated() && !(W->m_state & Desktop::View::WINDOW_STATE_PINNED))
            box.translate(WS->m_renderOffset->value());
        box.translate(W->presentation().floatingOffset());
        return withMargins(box).expand(2);
    }

    void CDripTransformer::preWindowRender(Render::CRenderContext& ctx, CSurfacePassElement::SRenderData* pRenderData) {
        // Hyprland transforms the window canvas, then (only if the window blurs) the blur alpha matte, in that
        // order, once per drawTransformedWindow. Remember per render context whether a matte call will follow.
        const auto W      = m_window.lock();
        const bool EXPECT = W && pRenderData && !ctx.m_renderingSnapshot && W->shouldBlur(pRenderData->workspacePresentation);
        for (auto& e : m_ctx) {
            if (e.ctx == &ctx) {
                e.expectMatte = EXPECT;
                e.calls       = 0;
                return;
            }
        }
        if (m_ctx.size() >= 8)
            m_ctx.erase(m_ctx.begin());
        m_ctx.push_back({.ctx = &ctx, .expectMatte = EXPECT, .calls = 0});
    }

    bool CDripTransformer::consumeMatte(const Render::CRenderContext& ctx) {
        for (auto& e : m_ctx) {
            if (e.ctx == &ctx) {
                const bool MATTE = e.expectMatte && (e.calls & 1);
                e.calls++;
                return MATTE;
            }
        }
        return false;
    }

    static unsigned drainGLErrors() {
        unsigned n = 0;
        while (glGetError() != GL_NO_ERROR && n < 32)
            n++;
        return n;
    }

    Render::SWindowTransformBuffer CDripTransformer::transform(Render::CRenderContext& ctx, const Render::SWindowTransformBuffer& in,
                                                               const Render::SWindowTransformContext& context) {
        const bool MATTE = consumeMatte(ctx);
        if (!m_live || !isActive() || context.standalone || context.renderingSnapshot || !in.framebuffer)
            return in;
        const auto MON   = context.monitor.lock();
        const auto W     = m_window.lock();
        const auto INTEX = in.framebuffer->getTexture();
        if (!MON || !W || !INTEX || !INTEX->m_texID || !(MON->m_scale > 0.F))
            return in;

        try {
            std::string err;
            if (!fx::ensure(err)) {
                goInert("effects failed to initialize: " + err);
                return in;
            }
            if (!fx::ready(m_kind))
                return in; // this effect failed to build: the plain window (logged once at init)

            const double S    = MON->m_scale;
            const CBox   OUTC = Render::pixelBoxForLogical(context.outputBox.copy().expand(1.0 / S), S);
            if (OUTC.empty() || OUTC.w > 16384 || OUTC.h > 16384)
                return in;
            const auto OUT = g_pHyprRenderer->getWorkBuffer(ctx, OUTC.size());
            if (!OUT || !OUT->getTexture())
                return {.framebuffer = in.framebuffer, .box = in.box, .success = false};

            // the window surface box in monitor px (context.currentBox already has the workspace/floating offsets)
            const CBox     FULL = W->getFullWindowBoundingBox();
            const Vector2D OFF  = context.currentBox.pos() - FULL.pos();
            const Vector2D POS  = W->position(Desktop::View::IGeometric::GEOMETRIC_CURRENT) + OFF;
            const Vector2D SIZE = W->size(Desktop::View::IGeometric::GEOMETRIC_CURRENT);
            const CBox     WIN{POS.x * S, POS.y * S, std::max(SIZE.x, 1.0) * S, std::max(SIZE.y, 1.0) * S};
            const Vector2D TS = INTEX->m_size;
            if (TS.x < 1 || TS.y < 1)
                return in;

            drip::FrameInput fi;
            fx::fillCommon(fi);
            if (m_kind == drip::Kind::SMOKE || m_kind == drip::Kind::POUR)
                fi.smokeTheme = config::smokeTheme();
            fi.quietSilk = m_quiet;
            if (m_point) {
                fi.pointed  = true;
                fi.point[0] = (float)m_point->x;
                fi.point[1] = (float)m_point->y;
            }
            if (m_kind == drip::Kind::POUR) {
                const auto from = pour::spot(false, MON, W->m_workspace, CBox{POS.x + MON->m_position.x, POS.y + MON->m_position.y, SIZE.x, SIZE.y}, m_seed);
                fi.impact[0] = float(from.x);
                fi.impact[1] = float(from.y);
                fi.plainKnit = m_neat;
            }
            fi.windowTex = INTEX->m_texID;
            // window uv (0..1, top-left) -> canvas texture coords (Hyprland FB textures: row 0 = top)
            const float TEXUV[9] = {(float)(WIN.w / TS.x), 0.F, 0.F, 0.F, (float)(WIN.h / TS.y), 0.F, (float)((WIN.x - in.box.x) / TS.x),
                                    (float)((WIN.y - in.box.y) / TS.y), 1.F};
            std::copy(TEXUV, TEXUV + 9, fi.texUV);
            fi.box[0]     = (float)(WIN.x - OUTC.x);
            fi.box[1]     = (float)(WIN.y - OUTC.y);
            fi.box[2]     = (float)WIN.w;
            fi.box[3]     = (float)WIN.h;
            fi.fbSize[0]  = (float)OUTC.w;
            fi.fbSize[1]  = (float)OUTC.h;
            fi.outRect[0] = 0.F;
            fi.outRect[1] = 0.F;
            fi.outRect[2] = (float)OUTC.w;
            fi.outRect[3] = (float)OUTC.h;
            fi.scale      = (float)S;
            // the pacer's frame time: every redraw between two steps shows the same instant (pacing.hpp)
            const auto NOW = g_pacer ? g_pacer->frameTime(MON) : Clock::now();
            fi.progress   = std::clamp(progress(NOW), 0.F, 1.F);
            fi.time       = config::debugHold() >= 0.F ? fi.progress * m_duration : std::max(0.F, std::chrono::duration<float>(NOW - m_start).count());
            fi.seed       = m_seed;
            fi.alpha      = 1.F;
            fi.matte      = MATTE ? 1 : 0;
            // Liquid and Spiral refract what is behind the window. During drawTransformedWindow the frame's main
            // work buffer (ctx.m_data.mainFB) holds everything drawn below this window (our extents are damaged
            // every frame, so that area is fresh). Normal monitor transform only; any doubt -> no refraction.
            const bool refracts = m_kind == drip::Kind::LIQUID || m_kind == drip::Kind::SPIRAL;
            if (refracts && !MATTE && config::refraction()) {
                const auto MAIN = ctx.m_data.mainFB;
                const auto MT   = MAIN ? MAIN->getTexture() : nullptr;
                if (MT && MT->m_texID && MAIN != OUT && MAIN != in.framebuffer && MON->m_transform == WL_OUTPUT_TRANSFORM_NORMAL &&
                    std::abs(MT->m_size.x - MON->m_transformedSize.x) < 0.5 && std::abs(MT->m_size.y - MON->m_transformedSize.y) < 0.5) {
                    fi.backTex          = MT->m_texID;
                    const float BUV[9] = {(float)(1.0 / MT->m_size.x), 0.F, 0.F, 0.F, (float)(1.0 / MT->m_size.y), 0.F, (float)(OUTC.x / MT->m_size.x),
                                          (float)(OUTC.y / MT->m_size.y), 1.F};
                    std::copy(BUV, BUV + 9, fi.backUV);
                }
            }
            const bool FS = Fullscreen::controller() && Fullscreen::controller()->isFullscreen(W);
            fi.radius     = FS ? 0.F : W->presentation().rounding() * (float)S;
            fi.roundPower = W->presentation().roundingPower();

            Render::GL::CFramebufferBindingGuard bindings{g_pHyprRenderer->glBackend()};
            auto                         state = ctx.saveDrawState();
            g_pHyprRenderer->bindFB(ctx, OUT);
            ctx.m_data.damage = CRegion{0, 0, OUTC.w, OUTC.h};
            ctx.m_data.fbSize = OUTC.size();
            g_pHyprRenderer->setProjectionType(ctx, Render::RPT_EXPORT);
            g_pHyprRenderer->draw(ctx, CClearPassElement::SClearData{CHyprColor(0, 0, 0, 0)});
            // fb px (top-left) -> clip for this target, exactly as Hyprland projects its own boxes onto it
            const auto M      = g_pHyprRenderer->projectBoxToTarget(ctx, CBox{0, 0, 1, 1}).getMatrix();
            fi.projection[0]  = M[0];
            fi.projection[1]  = M[3];
            fi.projection[2]  = M[6];
            fi.projection[3]  = M[1];
            fi.projection[4]  = M[4];
            fi.projection[5]  = M[7];
            fi.projection[6]  = M[2];
            fi.projection[7]  = M[5];
            fi.projection[8]  = M[8];

            if (!MATTE && (m_frames++ % 8) == 0)
                LOG(Log::TRACE, "[hypr-drip] {} frame {} p {:.3f} win {:x}", drip::kindName(m_kind), m_frames, fi.progress, (uintptr_t)W.get());
            if (!m_loggedFirst && !MATTE) {
                m_loggedFirst = true;
                LOG(Log::DEBUG, "[hypr-drip] first {} frame: canvas {} in {} tex {}x{} win {} scale {} proj [{:.5f} {:.5f} {:.5f} | {:.5f} {:.5f} {:.5f}]",
                    drip::kindName(m_kind), str(OUTC.x, OUTC.y, OUTC.w, OUTC.h), str(in.box.x, in.box.y, in.box.w, in.box.h), TS.x, TS.y,
                    str(WIN.x, WIN.y, WIN.w, WIN.h), S, M[0], M[1], M[2], M[3], M[4], M[5]);
            }

            if (const auto PRE = drainGLErrors(); PRE)
                LOG(Log::TRACE, "[hypr-drip] {} pre-existing GL error(s) before a drop-in (not ours)", PRE);
            {
                CGLStateGuard guard;
                CGLStateGuard::prepareForEffect();
                glViewport(0, 0, (GLsizei)OUTC.w, (GLsizei)OUTC.h);
                fx::lib()->draw(m_kind, fi);
            }
            if (const GLenum E = glGetError(); E != GL_NO_ERROR) {
                drainGLErrors();
                goInert(std::format("GL error 0x{:x} while drawing {}", (unsigned)E, drip::kindName(m_kind)));
                return in;
            }
            // The next step, only while we are actually drawn (an invisible effect costs nothing): the pacer asks
            // for it at the monitor's refresh, never faster (vblank-paced outputs: m_pendingFrame; unpaced
            // DisplayLink/evdi outputs and max_fps caps: its timer). Damage added in render.pre alone is
            // consumed by the frame being started and would not request another one.
            if (!MATTE && fi.progress < 1.F && g_pacer)
                g_pacer->wantNext(MON);
            return {.framebuffer = OUT, .box = OUTC};
        } catch (const std::exception& e) {
            goInert(std::string("exception in a drop-in: ") + e.what());
        } catch (...) { goInert("unknown exception in a drop-in"); }
        return in;
    }

    // ------------------------------------------------------------------------------------ manager

    COpenManager::~COpenManager() {
        // Hyprland owns the transformers; by now dropAll() removed them. Never leave dangling registrations.
        m_live.clear();
    }

    void COpenManager::add(CDripTransformer* t) {
        if (t && std::ranges::find(m_live, t) == m_live.end())
            m_live.push_back(t);
    }

    void COpenManager::remove(CDripTransformer* t) {
        std::erase(m_live, t);
    }

    void COpenManager::onWindowOpen(const PHLWINDOW& w) {
        if (!isActive() || !w)
            return;
        for (auto* t : m_live) {
            if (t->m_window.lock() == w)
                return; // already playing (re-map)
        }
        auto choice = chooseOpen(w);
        if (choice.kind == drip::Kind::NONE) {
            LOG(Log::DEBUG, "[hypr-drip] no open effect for {}: {}", w->metadata().appID(), choice.why);
            return;
        }
        if ((int)m_live.size() >= config::maxConcurrent()) {
            LOG(Log::DEBUG, "[hypr-drip] no open effect for {}: max_concurrent reached", w->metadata().appID());
            return;
        }
        const auto& TL = w->effects().transformers();
        if (!TL)
            return;
        fx::lib(); // before the effect's clock starts

        // Replace Hyprland's windowsIn popin: the effect is the entrance, and it needs a stable target rect
        // (stars land on the final geometry; a 70% -> 100% spring under it would double-animate). The fade is
        // ours too, otherwise the reveal would be dimmed by a parallel 0 -> 1 fade. keep_popin = on top of it.
        if (!config::keepPopin()) {
            w->positionAnimation()->warp();
            w->sizeAnimation()->warp();
        }
        w->presentation().alpha(Desktop::View::WINDOW_ALPHA_FADE)->setValueAndWarp(1.F);

        static std::mt19937 rng{std::random_device{}()};
        const float         DSEED = config::debugSeed();
        float               SEED  = DSEED >= 0.F ? DSEED : std::min(std::uniform_real_distribution<float>(0.F, 1.F)(rng), 0.99999F);
        std::optional<Vector2D> pointer; // across the window, 0..1
        if (const auto AT = Pointer::mgr() ? Pointer::mgr()->position() : Vector2D{-1e6, -1e6}; w->getFullWindowBoundingBox().containsPoint(AT))
            pointer = (AT - w->position(Desktop::View::IGeometric::GEOMETRIC_GOAL)) / w->size(Desktop::View::IGeometric::GEOMETRIC_GOAL);
        const bool          SILK = choice.kind == drip::Kind::SILK, QUIET = SILK && config::quietSilk();
        if (SILK) { // never the same trick twice in a row
            for (int i = 0; i < 24 && !QUIET && DSEED < 0.F && int(drip::trickOf(SEED, true, false)) == m_lastTrick; ++i)
                SEED = std::uniform_real_distribution<float>(0.F, .99999F)(rng);
            m_lastTrick = int(drip::trickOf(SEED, true, QUIET));
            choice.duration *= drip::silkLength(SEED, true, QUIET);
        }
        auto*               T    = TL->emplace<CDripTransformer>(PHLWINDOWREF{w}, choice.kind, choice.duration, choice.kind == drip::Kind::DAYBREAK ? pickEclipse(true, pointer) : SEED);
        if (!T)
            return;
        if (SILK) {
            T->m_quiet = QUIET;
            const auto     MON = w->m_monitor.lock();
            const Vector2D POS = w->position(Desktop::View::IGeometric::GEOMETRIC_GOAL);
            if (MON) {
                if (const auto POINT = config::silkPoint(MON->m_size))
                    T->m_point = *POINT + MON->m_position - POS;
            }
        }
        if (choice.kind == drip::Kind::POUR) {
            T->m_neat = config::neat();
            T->m_seed = T->m_neat ? drip::neatSeed : pour::fresh(false, SEED, rng);
        }
        g_pHyprRenderer->damageWindow(w);
        g_pHyprRenderer->damageBox(T->extentsGlobal());
        rememberEffect(true, choice.kind);
        LOG(Log::DEBUG, "[hypr-drip] {} for {}: {} ({:.2f}s)", drip::kindName(choice.kind), w->metadata().appID(), w->metadata().title(), choice.duration);
    }

    void COpenManager::retire(CDripTransformer* t, bool damage) {
        if (!t->m_live)
            return;
        if (damage) {
            const CBox E = t->extentsGlobal(); // while still live: includes the margins
            if (!E.empty())
                g_pHyprRenderer->damageBox(E);
        }
        t->m_live = false;
    }

    void COpenManager::onWindowClose(const PHLWINDOW& w) {
        if (!w)
            return;
        bool any = false;
        for (auto* t : std::vector<CDripTransformer*>(m_live)) {
            if (t->m_window.lock() == w) {
                retire(t, true);
                any = true;
            }
        }
        if (any && w->effects().transformers())
            w->effects().transformers()->removeInactive();
    }

    // Would Hyprland draw this window on a shown workspace? (pinned, the active/special workspace, or the one
    // sliding out). Effects elsewhere get no damage and no frames: an invisible effect costs nothing.
    static bool shown(const PHLWINDOW& w) {
        if (!w || !w->mapped())
            return false;
        if (w->m_state & Desktop::View::WINDOW_STATE_PINNED)
            return true;
        const auto WS = w->m_workspace;
        return WS && (WS->visible() || WS->m_forceRendering);
    }

    bool COpenManager::visibleOn(const PHLMONITOR& m) const {
        if (!m || m_live.empty())
            return false;
        const CBox MB = m->logicalBox();
        for (const auto* t : m_live) {
            if (!t->m_live)
                continue;
            const auto W = t->m_window.lock();
            if (shown(W) && !t->extentsGlobal().intersection(MB).empty())
                return true;
        }
        return false;
    }

    void COpenManager::damageOn(const PHLMONITOR& m) {
        if (!m || m_live.empty())
            return;
        const CBox MB = m->logicalBox();
        for (const auto* t : m_live) {
            if (!t->m_live)
                continue;
            const auto W = t->m_window.lock();
            if (!shown(W))
                continue;
            // this monitor only (IHyprRenderer::damageBox would wake every monitor the box touches, each of
            // which has its own pace); same transform as damageBox. NB: damageBox(box, true) adds nothing in 0.57.2.
            const CBox E = t->extentsGlobal().intersection(MB);
            if (!E.empty())
                m->addDamage(E.copy().translate(-m->m_position).scale(m->m_scale).round());
        }
    }

    void COpenManager::sweep() {
        if (m_live.empty())
            return;
        const auto             NOW = Clock::now();
        std::vector<PHLWINDOW> cleanup;
        for (auto* t : std::vector<CDripTransformer*>(m_live)) {
            const auto W = t->m_window.lock();
            if (!W) // window object gone: Hyprland destroyed the transformer with it (we are unregistered then)
                continue;
            if (t->m_live && (t->progress(NOW) >= 1.F || !W->mapped() || !isActive()))
                retire(t, true);
            if (!t->m_live)
                cleanup.push_back(W);
        }
        for (const auto& W : cleanup) {
            if (W->effects().transformers())
                W->effects().transformers()->removeInactive(); // destroys our retired transformers (unregisters them)
        }
        if (!cleanup.empty())
            fx::rest();
    }

    void COpenManager::dropAll(const char* why) {
        if (m_live.empty())
            return;
        LOG(Log::DEBUG, "[hypr-drip] dropping {} drop-in(s): {}", m_live.size(), why);
        std::vector<PHLWINDOW> windows;
        for (auto* t : std::vector<CDripTransformer*>(m_live)) {
            retire(t, true);
            if (const auto W = t->m_window.lock(); W)
                windows.push_back(W);
        }
        for (const auto& W : windows) {
            if (W->effects().transformers())
                W->effects().transformers()->removeInactive();
        }
        // anything still registered belongs to a window object we can no longer reach: never touch it again
        if (!m_live.empty())
            LOG(Log::ERR, "[hypr-drip] {} drop-in(s) could not be removed", m_live.size());
    }

DRIP_NS_END
