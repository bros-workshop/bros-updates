// The cube as one opaque render-pass element covering the whole monitor. Holds references to the face
// framebuffers so they outlive the frame even if the transition ends meanwhile.
#pragma once

#include "cube_renderer.hpp"

#include <hyprland/src/render/Framebuffer.hpp>
#include <hyprland/src/render/pass/PassElement.hpp>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip KF_LOCAL {

    class CCubePassElement : public IPassElement {
      public:
        CCubePassElement(SCubeFrame&& f, std::vector<SP<Render::IFramebuffer>>&& keep) : m_frame(std::move(f)), m_keep(std::move(keep)) {}
        virtual ~CCubePassElement() = default;

        virtual std::vector<UP<IPassElement>> draw(Render::CRenderContext& ctx) override;
        virtual bool                          needsLiveBlur(Render::CRenderContext& ctx) override {
            return false;
        }
        virtual bool needsPrecomputeBlur(Render::CRenderContext& ctx) override {
            return false;
        }
        virtual std::optional<CBox> boundingBox(Render::CRenderContext& ctx) override;
        virtual CRegion             opaqueRegion(Render::CRenderContext& ctx) override;
        virtual bool                undiscardable(Render::CRenderContext& ctx) override {
            return true;
        }
        virtual const char* passName() override {
            return "CKickflipCubePassElement";
        }
        virtual ePassElementType type() override {
            return EK_CUSTOM;
        }

      private:
        SCubeFrame                            m_frame;
        std::vector<SP<Render::IFramebuffer>> m_keep;
    };

    // debug only (plugin:kickflip:debug_dump): appended after the overlays, reads back the finished work
    // buffer (cube + bar + popups; no cursor) and writes it as a PPM
    class CDumpPassElement : public IPassElement {
      public:
        explicit CDumpPassElement(std::string dir) : m_dir(std::move(dir)) {}
        virtual ~CDumpPassElement() = default;
        virtual std::vector<UP<IPassElement>> draw(Render::CRenderContext& ctx) override;
        virtual bool                          needsLiveBlur(Render::CRenderContext& ctx) override {
            return false;
        }
        virtual bool needsPrecomputeBlur(Render::CRenderContext& ctx) override {
            return false;
        }
        virtual bool undiscardable(Render::CRenderContext& ctx) override {
            return true;
        }
        virtual const char* passName() override {
            return "CKickflipDumpPassElement";
        }
        virtual ePassElementType type() override {
            return EK_CUSTOM;
        }

      private:
        std::string m_dir;
    };
}

#pragma GCC visibility pop
