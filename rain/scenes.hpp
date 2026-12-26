// SPDX-License-Identifier: MIT
// Every living wallpaper, one include and one line each. rain/scenes.json says which pictures it moves in.
#pragma once
#include "scenes/moonshine.hpp"
#include "scenes/probe.hpp"
#include "scenes/totality.hpp"
#include "scenes/rabbit.hpp"

template <class S> std::unique_ptr<LivingScene> makeLiving(int w, int h, const LivingLook &look) {
    if constexpr (std::is_constructible_v<S, int, int, const LivingLook &>)
        return std::make_unique<S>(w, h, look);
    else
        return (void)look, std::make_unique<S>(w, h);
}

inline const LivingKind livingKinds[] = {
    {"moonshine", 1, makeLiving<MoonshineScene>},
    {"probe", .5, makeLiving<ProbeScene>},
    {"totality", 1, makeLiving<TotalityScene>},
    {"rabbit", 1, makeLiving<RabbitScene>},
};

inline const LivingKind *findLiving(const std::string &name) {
    for (const auto &k : livingKinds)
        if (name == k.name)
            return &k;
    return nullptr;
}
