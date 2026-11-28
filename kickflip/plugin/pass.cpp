#include "pass.hpp"
#include "manager.hpp"

#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/render/Context.hpp>
#include <hyprland/src/render/gl/GLFramebuffer.hpp>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip {

    std::vector<UP<IPassElement>> CCubePassElement::draw(Render::CRenderContext& ctx) {
        // never let an exception unwind into Hyprland's render loop
        try {
            if (g_kf && isActive()) {
                auto& R = g_kf->renderer();
                R.timerBegin(CCubeRenderer::TIMER_DRAW);
                R.draw(m_frame);
                R.timerEnd(CCubeRenderer::TIMER_DRAW);
                if (const GLenum ERR = glGetError(); ERR != GL_NO_ERROR) {
                    while (glGetError() != GL_NO_ERROR) {}
                    goInert(std::format("GL error 0x{:x} while drawing the cube", (unsigned)ERR));
                }
            }
        } catch (const std::exception& e) { goInert(std::string("exception while drawing: ") + e.what()); } catch (...) {
            goInert("unknown exception while drawing");
        }
        return {};
    }

    std::vector<UP<IPassElement>> CDumpPassElement::draw(Render::CRenderContext& ctx) {
        try {
            if (!g_kf || !isActive() || !ctx.m_data.currentFB)
                return {};
            const auto GLFB = dynamicPointerCast<Render::GL::CGLFramebuffer>(ctx.m_data.currentFB);
            if (GLFB)
                g_kf->renderer().dumpFrame(m_dir, (int)ctx.m_data.currentFB->m_size.x, (int)ctx.m_data.currentFB->m_size.y, GLFB->getFBID());
        } catch (...) {}
        return {};
    }

    // monitor-local logical coordinates
    std::optional<CBox> CCubePassElement::boundingBox(Render::CRenderContext& ctx) {
        const auto MON = ctx.m_data.pMonitor.lock();
        if (!MON)
            return std::nullopt;
        return CBox{0, 0, MON->m_size.x, MON->m_size.y};
    }

    CRegion CCubePassElement::opaqueRegion(Render::CRenderContext& ctx) {
        const auto MON = ctx.m_data.pMonitor.lock();
        if (!MON)
            return {};
        return CRegion{0, 0, MON->m_size.x, MON->m_size.y};
    }
}

#pragma GCC visibility pop
