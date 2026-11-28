#include "pass_element.hpp"

DRIP_NS_BEGIN

    std::vector<UP<IPassElement>> CDripPassElement::draw(Render::CRenderContext& ctx) {
        // never let an exception unwind into Hyprland's render loop
        try {
            if (g_burns && isActive())
                g_burns->drawBurn(ctx, m_data);
        } catch (const std::exception& e) { goInert(std::string("exception while drawing: ") + e.what()); } catch (...) {
            goInert("unknown exception while drawing");
        }
        return {};
    }

DRIP_NS_END
