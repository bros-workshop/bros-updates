#include "walls.hpp"
#include "access.hpp"

#include <hyprland/src/config/ConfigValue.hpp>
#include <hyprland/src/desktop/view/LayerSurface.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/render/pass/TexPassElement.hpp>
#include <hyprland/src/state/MonitorState.hpp>
#include <hyprland/src/state/WorkspaceState.hpp>
#include <hyprland/src/workspace/HLWorkspace.hpp>

#include <wlr-layer-shell-unstable-v1.hpp>

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <filesystem>
#include <format>
#include <fstream>
#include <unistd.h>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip {

    namespace {
        // ${HYPRBRO_KICKFLIP_STATE_DIR:-${HYPRBRO_STATE:-${XDG_STATE_HOME:-~/.local/state}/hyprbro}} (same order as the
        // crash sentinel, so nested tests stay in their sandbox)
        std::string stateDir() {
            for (const char* v : {"HYPRBRO_KICKFLIP_STATE_DIR", "HYPRBRO_STATE"})
                if (const char* d = std::getenv(v); d && *d == '/')
                    return d;
            if (const char* x = std::getenv("XDG_STATE_HOME"); x && *x == '/')
                return std::string{x} + "/hyprbro";
            if (const char* h = std::getenv("HOME"); h && *h == '/')
                return std::string{h} + "/.local/state/hyprbro";
            return {};
        }

        bool isSpecialWs(const PHLWORKSPACE& ws) {
            return ws && ws->type() == Workspace::eWorkspaceType::SPECIAL;
        }
    }

    void CWalls::init() {
        if (const char* S = std::getenv("HYPRLAND_INSTANCE_SIGNATURE"); S)
            m_instance = S;
        const auto DIR = stateDir();
        if (!DIR.empty())
            m_flagPath = DIR + "/kickflip/walls.json";
    }

    bool CWalls::wanted() const {
        return available && isActive() && config::walls() && !config::wallpapers().empty();
    }

    std::string CWalls::pathFor(const PHLMONITOR& mon, const PHLWORKSPACE& ws) {
        if (!mon || !ws || isSpecialWs(ws))
            return {};
        auto& M = m_mons[mon.get()];
        if (ws->numberedID()) {
            auto p = config::wallpaperFor((int64_t)*ws->numberedID());
            if (!p.empty() && ws == mon->m_activeWorkspace)
                M.sticky = p;
            return p;
        }
        return M.sticky; // a named workspace keeps what the monitor shows (longboard's rule)
    }

    bool CWalls::activeOn(const PHLMONITOR& mon) const {
        if (!mon)
            return false;
        const auto IT = m_mons.find(mon.get());
        return IT != m_mons.end() && IT->second.active;
    }

    bool CWalls::needsFullFrame(const PHLMONITOR& mon) const {
        if (!mon)
            return false;
        const auto IT = m_mons.find(mon.get());
        if (IT == m_mons.end() || !IT->second.active || !wanted())
            return false; // walls isn't drawing here: Hyprland's (static) background, Hyprland's damage
        const auto& M = IT->second;
        if (M.changed || M.activeWs.lock() != mon->m_activeWorkspace)
            return true; // it just moved (draw where it lands in full), or a switch walls hasn't drawn yet
        for (const auto& weak : State::Workspace::state()->workspaces()) {
            const auto W = weak.lock();
            if (W && W->m_monitor == mon && !isSpecialWs(W) &&
                ((W->m_renderOffset && W->m_renderOffset->isBeingAnimated()) || (W->m_alpha && W->m_alpha->isBeingAnimated())))
                return true;
        }
        return false;
    }

    // A decoded picture never changes in place. The name tells pacer's live blur cache that the same texture in the
    // same place is the same wallpaper, so glass over it is not blurred again each frame.
    class CWallPassElement final : public CTexPassElement {
      public:
        using CTexPassElement::CTexPassElement;
        const char* passName() override {
            return "CKickflipWall";
        }
    };

    bool CWalls::drawBackground(Render::CRenderContext& ctx, const PHLMONITOR& mon, const Time::steady_tp& now, const PHLWORKSPACE& ws) {
        if (!mon)
            return false;
        // keep the flag file in step even when options change without a config reload (`hyprctl eval`): one compare
        // per frame, a file write only when the state flips
        if (const bool WANT = wanted(); WANT != m_flagWritten)
            writeFlag(WANT);
        auto& M = m_mons[mon.get()];
        auto  fallback = [&](eFell why) {
            // handing the background back to the client's layer changes what the pre-blur reads: re-blur now
            if (M.active || !M.lastSig.empty()) {
                mon->m_blurFBDirty = true;
                M.blurDirties++;
            }
            M.lastSig.clear();
            M.active = false;
            if (why != FELL_NOT_WANTED)
                M.fell[why]++;
            return false;
        };
        if (!wanted())
            return fallback(FELL_NOT_WANTED);
        if (mon->isMirror() || mon->inHDR() || mon->m_transformedSize.x < 2 || mon->m_transformedSize.y < 2)
            return fallback(FELL_OUTPUT);

        // the workspaces this frame shows: the active one plus any sliding / fading / swiped-in neighbor
        struct SVis {
            PHLWORKSPACE         ws;
            std::string          path;
            SP<Render::ITexture> tex;
            Vector2D             off;
            float                alpha  = 1.F;
            bool                 active = false;
        };
        std::vector<SVis> vis;
        for (const auto& weak : State::Workspace::state()->workspaces()) {
            const auto W = weak.lock();
            if (!W || W->m_monitor != mon || isSpecialWs(W))
                continue;
            const bool ACTIVE = W == mon->m_activeWorkspace;
            const bool MOVING = (W->m_renderOffset && W->m_renderOffset->isBeingAnimated()) || (W->m_alpha && W->m_alpha->isBeingAnimated()) || W->m_forceRendering;
            if (!ACTIVE && !MOVING)
                continue;
            SVis v{.ws = W, .path = pathFor(mon, W), .active = ACTIVE};
            if (v.path.empty())
                return fallback(FELL_NO_PICTURE); // something visible walls has no picture for: Hyprland draws (the client's layer)
            v.off   = (W->m_renderOffset ? W->m_renderOffset->value() : Vector2D{}) * mon->m_scale;
            v.alpha = W->m_alpha ? std::clamp(W->m_alpha->value(), 0.F, 1.F) : 1.F;
            vis.push_back(std::move(v));
        }
        if (vis.empty())
            return fallback(FELL_NO_PICTURE);
        const int W = (int)std::lround(mon->m_transformedSize.x), H = (int)std::lround(mon->m_transformedSize.y);

        // The active workspace moves with nothing beside it in two cases; both fill the side it uncovers, where the
        // neighbor would be (one workspace distance away: the monitor plus gaps_workspaces):
        // - right after a switch: the workspace we came from may be gone already (an empty one is destroyed the moment
        //   it is left), so while the new one slides / fades in, the old picture fills the side it left;
        // - a stock swipe past the last workspace (workspace_swipe_create_new): Hyprland moves only the current one;
        //   the side it uncovers is the workspace the swipe would create (one id up, or down), with its own picture.
        for (const auto& v : vis) {
            if (!v.active)
                continue;
            if (M.activeWs.lock() != v.ws) {
                M.prevPath = M.activePath;
                M.prevWs   = M.activeWs;
                M.activeWs = v.ws;
                M.rested   = false;
            }
            M.activePath      = v.path;
            const bool MOVING = std::abs(v.off.x) > 0.5 || std::abs(v.off.y) > 0.5 || v.alpha < 0.999F;
            if (!MOVING)
                M.rested = true;
            const bool ALONE = std::ranges::none_of(vis, [](const SVis& o) { return !o.active; });
            if (!MOVING || !ALONE)
                break;
            const bool  FADE   = std::abs(v.off.x) < 0.5 && std::abs(v.off.y) < 0.5;
            const bool  HORIZ  = std::abs(v.off.x) >= std::abs(v.off.y);
            const double TOWARD = HORIZ ? v.off.x : v.off.y; // < 0: moved left / up, the side after it is uncovered
            std::string path;
            if (!M.rested)
                path = M.prevPath;
            else if (!FADE) {
                const auto ID = v.ws->numberedID();
                path          = ID ? config::wallpaperFor((int64_t)*ID + (TOWARD < 0 ? 1 : -1)) : M.sticky;
            }
            if (path.empty())
                return fallback(FELL_NO_PICTURE); // nothing to put there: Hyprland's own background this frame
            static auto  PGAP = CConfigValue<Config::INTEGER>("general:gaps_workspaces");
            const double DX = (mon->m_size.x + (double)*PGAP) * mon->m_scale, DY = (mon->m_size.y + (double)*PGAP) * mon->m_scale;
            SVis         p{.ws = nullptr, .path = path, .active = false};
            p.off = FADE ? Vector2D{} : // a fade: the old picture right underneath
                HORIZ    ? Vector2D{v.off.x - std::copysign(DX, v.off.x), v.off.y} :
                           Vector2D{v.off.x, v.off.y - std::copysign(DY, v.off.y)};
            vis.insert(vis.begin(), std::move(p));
            break;
        }
        for (auto& v : vis) {
            v.tex = m_store.get(v.path, W, H, config::wallpaperFit(), config::bg());
            if (!v.tex) {
                if (m_store.failed(v.path, W, H, config::wallpaperFit()))
                    return fallback(FELL_NO_PICTURE); // damaged or gone: another frame would not bring it
                // still decoding: the client's layer this frame, and a frame again soon
                if (!m_pending && onDecodePending)
                    onDecodePending();
                m_pending = true;
                return fallback(FELL_DECODING);
            }
        }

        if (config::debug() >= 2) {
            std::string d;
            for (const auto& v : vis)
                d += std::format(" [ws {} {} off {:.0f},{:.0f} a {:.2f}{}]", v.ws ? v.ws->displayName() : std::string{"(left)"}, std::filesystem::path(v.path).filename().string(), v.off.x, v.off.y, v.alpha,
                                 v.active ? " active" : "");
            logInfo("walls " + mon->m_name + ":" + d);
        }

        // what the pre-blur reads changed (a switch, every frame of a slide): blur the new background, in this frame
        std::string sig;
        for (const auto& v : vis)
            sig += std::format("{}@{:.0f},{:.0f}*{:.3f};", v.path, v.off.x, v.off.y, v.alpha);
        M.changed = sig != M.lastSig;
        if (M.changed) {
            // a switch, every frame of a slide, or taking over from the client's layer
            mon->m_blurFBDirty = true;
            M.blurDirties++;
            M.lastSig = sig;
        }

        // outgoing workspaces first at full strength, the active one last with its own alpha: a fade style is then a
        // true crossfade, a slide simply tiles
        std::ranges::stable_sort(vis, [](const SVis& a, const SVis& b) { return !a.active && b.active; });
        for (const auto& v : vis) {
            const float A = v.active ? v.alpha : (v.alpha > 0.001F ? 1.F : 0.F);
            if (A <= 0.001F)
                continue;
            CTexPassElement::SRenderData data;
            data.box = {v.off.x, v.off.y, (double)W, (double)H};
            data.tex = v.tex;
            data.a   = A;
            Render::IHyprRenderer::addPassElement(ctx, makeUnique<CWallPassElement>(std::move(data)));
        }
        // the rest of the background stage, as Hyprland would draw it: other background layers (desktop widgets),
        // the background fadeouts
        for (const auto& weak : mon->m_layerSurfaceLayers[ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND]) {
            const auto LS = weak.lock();
            if (!LS || config::wallpaperLayer(LS->m_namespace))
                continue;
            access::renderLayer(ctx, LS, mon, now, false, false, false);
        }
        access::renderFadeouts(ctx, mon, Desktop::FADEOUT_PLANE_LAYER_BACKGROUND, ws, Render::eSceneMode::MONITOR);

        for (const auto& v : vis)
            if (v.active) {
                if (M.shown != v.path)
                    m_wsChanges++;
                M.shown = v.path;
            }
        M.active = true;
        M.frames++;
        return true;
    }

    bool CWalls::pendingFrame() {
        const bool P = m_pending;
        m_pending    = false;
        return P;
    }

    void CWalls::writeFlag(bool want) {
        if (m_flagPath.empty() || want == m_flagWritten)
            return;
        std::error_code ec;
        if (want) {
            std::filesystem::create_directories(std::filesystem::path(m_flagPath).parent_path(), ec);
            const auto TMP = m_flagPath + ".tmp";
            {
                std::ofstream f(TMP, std::ios::trunc);
                if (!f)
                    return;
                f << std::format("{{\"version\": 1, \"instance\": \"{}\", \"pid\": {}, \"since\": {}, \"by\": \"hypr-kickflip\"}}\n", m_instance, (long)getpid(),
                                 (long long)std::time(nullptr));
            }
            std::filesystem::rename(TMP, m_flagPath, ec);
            m_flagWritten = !ec;
        } else {
            std::filesystem::remove(m_flagPath, ec);
            m_flagWritten = false;
        }
    }

    void CWalls::refresh() {
        const bool WANT = wanted();
        writeFlag(WANT);
        if (!WANT)
            for (auto& [k, m] : m_mons)
                m.active = false, m.lastSig.clear();
        // show the change now (and re-blur: the background changed)
        for (const auto& m : State::monitorState()->monitors())
            if (m) {
                m->m_blurFBDirty = true;
                g_pHyprRenderer->damageMonitor(m);
            }
    }

    void CWalls::monitorGone(const PHLMONITOR& mon) {
        if (mon)
            m_mons.erase(mon.get());
    }

    void CWalls::shutdown() {
        writeFlag(false);
        m_mons.clear();
        if (g_pHyprRenderer)
            for (const auto& m : State::monitorState()->monitors())
                if (m) {
                    m->m_blurFBDirty = true;
                    g_pHyprRenderer->damageMonitor(m);
                }
    }

    std::string CWalls::statusLine() const {
        if (!config::walls())
            return "walls: off (plugin:kickflip:walls)";
        if (config::wallpapers().empty())
            return "walls: idle (no per-workspace wallpapers: single mode)";
        std::string s = std::format("walls: {} | flag {}", wanted() ? "on" : "off (plugin inert)", m_flagWritten ? m_flagPath : std::string{"not written"});
        for (const auto& m : State::monitorState()->monitors()) {
            if (!m)
                continue;
            const auto IT = m_mons.find(m.get());
            if (IT == m_mons.end())
                continue;
            const auto& M = IT->second;
            std::string fell;
            for (const auto& [n, what] : {std::pair{M.fell[FELL_DECODING], "decoding"}, {M.fell[FELL_NO_PICTURE], "without a picture"}, {M.fell[FELL_OUTPUT], "HDR/mirror"}})
                if (n)
                    fell += std::format("{}{} {}", fell.empty() ? "" : ", ", n, what);
            s += std::format(" | {}: {} ({} frames, {} re-blurs; left to the client: {})", m->m_name,
                             M.active ? std::filesystem::path(M.shown).filename().string() : std::string{"client's layer"}, M.frames, M.blurDirties,
                             fell.empty() ? std::string{"none"} : fell);
        }
        return s;
    }
}

#pragma GCC visibility pop
