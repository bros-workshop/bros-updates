// Read the nested scene after Outline draws, without requesting any compositor damage.
#include <hyprland/src/event/EventBus.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/plugins/PluginAPI.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/render/Texture.hpp>
#include <hyprland/src/render/pass/PassElement.hpp>
#include <hyprland/src/state/MonitorState.hpp>
#include <GLES3/gl32.h>
#include <lua.hpp>

#include <cstdio>
#include <cstdlib>
#include <string>
#include <string_view>
#include <unistd.h>
#include <vector>

namespace {
    CHyprSignalListener stage;
    bool captureFrame = false;
    std::string captureOutput;

    int requestCapture(lua_State* lua, bool full) {
        const char* output = lua_tostring(lua, 1);
        for (const auto& monitor : State::monitorState()->monitors()) {
            if (monitor->m_name != (output ? output : "WLC"))
                continue;
            captureOutput = monitor->m_name;
            if (full) {
                monitor->m_blurFBDirty = true;
                monitor->addDamage(CBox{{}, monitor->m_transformedSize});
            } else {
                // Trigger a render without repairing stale content around the pointer or under the bar.
                monitor->addDamage(CBox{0, monitor->m_transformedSize.y - 1, 1, 1});
            }
        }
        return 0;
    }

    void savePixels(GLuint fb, int x, int y, int w, int h) {
        GLint read, oldPack, oldRowLength;
        glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &read);
        glGetIntegerv(GL_PIXEL_PACK_BUFFER_BINDING, &oldPack);
        glGetIntegerv(GL_PACK_ROW_LENGTH, &oldRowLength);
        if (w <= 0 || h <= 0)
            return;
        glBindFramebuffer(GL_READ_FRAMEBUFFER, fb);
        glBindBuffer(GL_PIXEL_PACK_BUFFER, 0);
        glPixelStorei(GL_PACK_ROW_LENGTH, 0);
        std::vector<unsigned char> pixels(size_t(w) * h * 4);
        glReadPixels(x, y, w, h, GL_RGBA, GL_UNSIGNED_BYTE, pixels.data());
        glPixelStorei(GL_PACK_ROW_LENGTH, oldRowLength);
        glBindBuffer(GL_PIXEL_PACK_BUFFER, oldPack);
        glBindFramebuffer(GL_READ_FRAMEBUFFER, read);

        if (auto* out = std::fopen("shot.tmp", "wb")) {
            std::fprintf(out, "P6\n%d %d\n255\n", w, h);
            std::vector<unsigned char> rgb(w * 3);
            for (int y = 0; y < h; y++) {
                const auto* src = pixels.data() + size_t(y) * w * 4;
                for (int x = 0; x < w; x++, src += 4) {
                    rgb[x * 3] = src[0];
                    rgb[x * 3 + 1] = src[1];
                    rgb[x * 3 + 2] = src[2];
                }
                std::fwrite(rgb.data(), 1, rgb.size(), out);
            }
            if (std::fclose(out) == 0)
                std::rename("shot.tmp", "shot.ppm");
        }
    }

    class Capture : public IPassElement {
      public:
        std::vector<UP<IPassElement>> draw(Render::CRenderContext&) override {
            GLint vp[4], draw;
            glGetIntegerv(GL_VIEWPORT, vp);
            glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &draw);
            savePixels(draw, vp[0], vp[1], vp[2], vp[3]);
            return {};
        }
        bool needsLiveBlur(Render::CRenderContext&) override { return false; }
        bool needsPrecomputeBlur(Render::CRenderContext&) override { return false; }
        bool undiscardable(Render::CRenderContext&) override { return true; }
        const char* passName() override { return "OutlineDamageCapture"; }
        ePassElementType type() override { return EK_CUSTOM; }
    };
}

APICALL EXPORT std::string PLUGIN_API_VERSION() {
    return HYPRLAND_API_VERSION;
}

APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE handle) {
    const char* sandbox = std::getenv("HYPRBRO_NO_LIVE");
    if (sandbox && std::string_view(sandbox) == "1" && std::string_view(__hyprland_api_get_hash()) == __hyprland_api_get_client_hash()) {
        HyprlandAPI::addLuaFunction(handle, "outlinecapture", "partial", [](lua_State* lua) { return requestCapture(lua, false); });
        HyprlandAPI::addLuaFunction(handle, "outlinecapture", "full", [](lua_State* lua) { return requestCapture(lua, true); });
        stage = Event::bus()->m_events.render.stage.listen([](const Event::SRenderStageEvent& event) {
            if (!event.monitor)
                return;
            if (captureOutput == event.monitor->m_name && event.stage == RENDER_POST) {
                captureOutput.clear();
                const auto texture = g_pHyprRenderer->createTexture(event.monitor->m_output->state->state().buffer);
                if (!texture || !texture->m_texID)
                    return;
                GLint oldRead;
                GLuint fb;
                glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &oldRead);
                glGenFramebuffers(1, &fb);
                glBindFramebuffer(GL_READ_FRAMEBUFFER, fb);
                glFramebufferTexture2D(GL_READ_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, texture->m_texID, 0);
                if (glCheckFramebufferStatus(GL_READ_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE)
                    savePixels(fb, 0, 0, texture->m_size.x, texture->m_size.y);
                glBindFramebuffer(GL_READ_FRAMEBUFFER, oldRead);
                glDeleteFramebuffers(1, &fb);
            }
            if (event.monitor->m_name != "WLC")
                return;
            if (event.stage == RENDER_PRE && access("capture.next", F_OK) == 0) {
                // Wait for the final repaint's damage. Later full frames can repair stale pixels,
                // so capture the partial frame that actually handled the commit.
                const auto pending = event.monitor->m_damage.getBufferDamage(1);
                const auto extents = pending.copy().getExtents();
                captureFrame = pending.containsPoint({664, 320}) &&
                               (extents.w < event.monitor->m_transformedSize.x || extents.h < event.monitor->m_transformedSize.y);
            }
            if (captureFrame && event.context && event.stage == RENDER_LAST_MOMENT) {
                unlink("capture.next");
                captureFrame = false;
                g_pHyprRenderer->addPassElement(event.context->get(), makeUnique<Capture>());
            }
        });
    }
    return {"outline-capture-damage", "Private test output capture", "BrOS", "1"};
}

APICALL EXPORT void PLUGIN_EXIT() {
    stage.reset();
}
