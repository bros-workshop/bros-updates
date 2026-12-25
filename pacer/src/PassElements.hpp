#pragma once

// Render::CRenderPass::m_passElements (private, and so is its element type: deduced, never spelled). See Access.hpp.

#include <hyprland/src/render/pass/Pass.hpp>

namespace {
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wnon-template-friend"
    template <typename Tag, auto Member>
    struct SStealAuto {
        friend auto stolenAuto(Tag) {
            return Member;
        }
    };
#pragma GCC diagnostic pop
    struct TPassElements {
        friend auto stolenAuto(TPassElements);
    };
    template struct SStealAuto<TPassElements, &Render::CRenderPass::m_passElements>;

    auto& passElements(Render::CRenderPass& pass) {
        return pass.*stolenAuto(TPassElements{});
    }
}
