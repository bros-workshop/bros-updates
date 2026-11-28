#include "capture.hpp"
#include "access.hpp"
#include "config.hpp"

#include <hyprland/src/desktop/view/LayerSurface.hpp>
#include <hyprland/src/managers/fullscreen/FullscreenController.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/render/pass/ClearPassElement.hpp>
#include <hyprland/src/render/pass/PreBlurElement.hpp>
#include <hyprland/src/render/pass/TexPassElement.hpp>
#include <hyprland/src/workspace/HLWorkspace.hpp>
#include <hyprutils/utils/ScopeGuard.hpp>

#include <GLES3/gl32.h>
#include <wlr-layer-shell-unstable-v1.hpp>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip {

    namespace {
        void compose(Render::CRenderContext& ctx, PHLMONITOR mon, PHLWORKSPACE ws, const SCaptureOptions& o, const Time::steady_tp& now) {
            constexpr auto MODE = Render::eSceneMode::WORKSPACE_WITH_SHELL;

            if (o.wallpaper) {
                // this face's own wallpaper, drawn the way Hyprland draws its background texture, instead of the
                // wallpaper client's layer (which shows the active workspace's image); other background layers
                // (desktop widgets) still go on top
                CTexPassElement::SRenderData data;
                data.box = {0, 0, mon->m_transformedSize.x, mon->m_transformedSize.y};
                data.tex = o.wallpaper;
                Render::IHyprRenderer::addPassElement(ctx, makeUnique<CTexPassElement>(std::move(data)));
                for (auto const& weak : mon->m_layerSurfaceLayers[ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND]) {
                    const auto LS = weak.lock();
                    if (!LS || config::wallpaperLayer(LS->m_namespace))
                        continue;
                    access::renderLayer(ctx, LS, mon, now, false, false, true);
                }
            } else
                // wallpaper: Hyprland's own background + background layers (+ their fadeouts)
                access::renderMonitorBackground(ctx, mon, now, ws, MODE);

            // bottom layers, minus the excluded ones (the cursor plasma follows the pointer, not a workspace)
            for (auto const& weak : mon->m_layerSurfaceLayers[ZWLR_LAYER_SHELL_V1_LAYER_BOTTOM]) {
                const auto LS = weak.lock();
                if (!LS || config::excludedLayer(LS->m_namespace))
                    continue;
                access::renderLayer(ctx, LS, mon, now, false, false, true);
            }
            if (ws)
                access::renderFadeouts(ctx, mon, Desktop::FADEOUT_PLANE_LAYER_BOTTOM, ws, MODE);

            if (ws) {
                if (g_pHyprRenderer->preBlurQueued(ctx))
                    Render::IHyprRenderer::addPassElement(ctx, makeUnique<CPreBlurElement>());

                // workspace-scene presentation: no workspace offset/alpha, pinned floating windows skipped
                // (they stay on screen above the cube instead)
                if (Fullscreen::controller()->hasFullscreen(ws))
                    access::renderWorkspaceWindowsFullscreen(ctx, mon, ws, now, MODE);
                else
                    access::renderWorkspaceWindows(ctx, mon, ws, now, MODE);
            }

            if (o.withTopLayers) {
                for (auto const& weak : mon->m_layerSurfaceLayers[ZWLR_LAYER_SHELL_V1_LAYER_TOP]) {
                    const auto LS = weak.lock();
                    if (!LS || config::excludedLayer(LS->m_namespace))
                        continue;
                    access::renderLayer(ctx, LS, mon, now, false, false, true);
                }
                if (ws)
                    access::renderFadeouts(ctx, mon, Desktop::FADEOUT_PLANE_LAYER_TOP, ws, MODE);
            }
        }
    }

    unsigned faceTexture(const SP<Render::IFramebuffer>& fb) {
        if (!fb || !fb->isAllocated())
            return 0;
        const auto TEX = fb->getTexture();
        return TEX ? TEX->m_texID : 0;
    }

    bool captureFace(PHLMONITOR mon, PHLWORKSPACE ws, SP<Render::IFramebuffer>& fb, SP<Render::CSceneResources>& scene, const SCaptureOptions& o, std::string& err) {
        auto* R = g_pHyprRenderer.get();
        if (!R || !mon || !mon->m_output) {
            err = "no renderer/monitor";
            return false;
        }
        if (R->context().active()) {
            err = "a render context is active";
            return false;
        }

        const Vector2D  SIZE = mon->m_transformedSize;
        const DRMFormat FMT  = mon->useFP16() ? DRM_FORMAT_ABGR16161616F : DRM_FORMAT_ABGR8888;
        if (SIZE.x < 1 || SIZE.y < 1) {
            err = "monitor has no size";
            return false;
        }
        if (!fb)
            fb = R->createFB("kickflip face");
        if (!fb) {
            err = "createFB failed";
            return false;
        }
        if (!fb->isAllocated() || fb->m_size != SIZE || fb->m_drmFormat != FMT) {
            if (!fb->alloc((int)SIZE.x, (int)SIZE.y, FMT)) {
                err = "framebuffer allocation failed";
                return false;
            }
        }
        const auto DESC = mon->workBufferImageDescription();
        fb->setImageDescription(DESC);
        if (!scene)
            scene = makeShared<Render::CSceneResources>(R->createFB("kickflip face blur"), Render::SSceneBufferDescription{.format = FMT, .imageDescription = DESC});

        Render::SRenderOptions opts;
        opts.sceneResources = scene;
        CRegion damage{0, 0, SIZE.x, SIZE.y};
        if (!access::beginRender(mon, damage, Render::RENDER_MODE_FULL_FAKE, fb, false, opts)) {
            err = "beginRender failed";
            return false;
        }
        bool                                finishing = false;
        const Hyprutils::Utils::CScopeGuard ABORT([&] {
            if (!finishing)
                R->abortRender();
        });

        // beginRender() -> CSceneResources::prepare() marks the isolated blur dirty on EVERY capture, so each face
        // capture re-blurred the whole (identical) background. The blur FB keeps its content when re-allocated at
        // the same size (IFramebuffer::alloc early-out), so a still-valid blur only needs to be marked complete.
        // (Perf review docs/perf/kickflip.md; the caller decides validity: manager.cpp ensureCaptured.)
        if (o.reuseBlur && scene->blurFramebuffer() && scene->blurFramebuffer()->isAllocated())
            scene->completePreBlur();

        auto& ctx                  = R->context();
        ctx.m_blockSurfaceFeedback = !o.feedback;
        ctx.m_renderingCapture     = false;

        R->draw(ctx, CClearPassElement::SClearData{CHyprColor(0, 0, 0, 1)});
        R->startRenderPass(ctx);
        compose(ctx, mon, ws, o, Time::steadyNow());

        finishing = true;
        R->endRender();

        // trilinear sampling for the turned/zoomed faces (a 1:1 face samples level 0 exactly)
        if (const auto TEX = faceTexture(fb); TEX) {
            GLint prev = 0;
            glGetIntegerv(GL_TEXTURE_BINDING_2D, &prev);
            glBindTexture(GL_TEXTURE_2D, TEX);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
            glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
            glGenerateMipmap(GL_TEXTURE_2D);
            glBindTexture(GL_TEXTURE_2D, (GLuint)prev);
        }
        return true;
    }
}

#pragma GCC visibility pop
