// The one effect library instance (GL programs) shared by the open and the close path. Lives on Hyprland's
// EGL context; created lazily the first time an effect draws (or in PLUGIN_INIT when GL is already up).
#pragma once

#include "globals.hpp"
#include "rules.hpp"

#include "../effect/Effects.hpp"

DRIP_NS_BEGIN namespace fx {

    // Requires Hyprland's context to be current. Returns false (+err, once) if the burn cannot be built.
    bool ensure(std::string& err);
    bool ready(drip::Kind k);
    drip::EffectLibrary* lib();
    // Queue preparation on a separate shared EGL context. Never waits for a build.
    void requestFire(int fire);
    void reportPreparedFire();
    std::string fireStatus();
    config::SFire fireForClose();
    // Free GL objects (context must be current) and the library.
    void destroy();
    // Fill the per-frame constants every effect shares (palette, fire, quality) from the config.
    void fillCommon(drip::FrameInput& in, const config::SFire* fire = nullptr);

} DRIP_NS_END
