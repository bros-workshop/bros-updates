// Custom render-pass element: Hyprland 0.57 renders through a deferred pass (renderFadeouts only *adds*
// elements; CRenderPass::render() draws them later with damage/occlusion bookkeeping). Our close effect
// is drawn from draw() of this EK_CUSTOM element, at exactly the spot Hyprland's own fadeout texture would be.
#pragma once

#include "close_manager.hpp"

#include <hyprland/src/render/pass/PassElement.hpp>

DRIP_NS_BEGIN

    class CDripPassElement : public IPassElement {
      public:
        explicit CDripPassElement(SBurnDrawData&& data) : m_data(std::move(data)) {}
        virtual ~CDripPassElement() = default;

        virtual std::vector<UP<IPassElement>> draw(Render::CRenderContext& ctx) override;
        virtual bool                          needsLiveBlur(Render::CRenderContext& ctx) override {
            return false;
        }
        virtual bool needsPrecomputeBlur(Render::CRenderContext& ctx) override {
            return false;
        }
        // monitor-local logical coords; lets the pass skip us when nothing in our area is damaged
        virtual std::optional<CBox> boundingBox(Render::CRenderContext& ctx) override {
            return m_data.boundsLogical;
        }
        virtual const char* passName() override {
            return "CDripPassElement";
        }
        virtual ePassElementType type() override {
            return EK_CUSTOM;
        }

      private:
        SBurnDrawData m_data;
    };

DRIP_NS_END
