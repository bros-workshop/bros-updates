// The one effect library instance (GL programs) shared by the open and the close path. Lives on Hyprland's
// EGL context; created lazily the first time an effect draws (or in PLUGIN_INIT when GL is already up).
#pragma once

#include "globals.hpp"
#include "rules.hpp"

#include "../effect/Effects.hpp"

DRIP_NS_BEGIN namespace fx {

    // Requires Hyprland's context to be current. Builds the effects' programs on the worker thread; the timer
    // finishes the job on this thread and calls `failed` if the burn cannot be built. False: no worker, use ensure().
    bool begin(void (*failed)(const std::string&));
    // Requires Hyprland's context to be current. Returns false (+err, once) if the burn cannot be built.
    // While begin() is at work this helps, waits and finishes, so an effect needed early still plays.
    bool ensure(std::string& err);
    bool ready(drip::Kind k);
    drip::EffectLibrary* lib(); // finishes what begin() started. Call before an effect's clock starts.
    // Queue preparation on a separate shared EGL context. Never waits for a build.
    void requestFire(int fire);
    void reportPreparedFire();
    std::string fireStatus();
    config::SFire fireForClose();
    // An effect finished. When none is left, free what only a running one needs.
    void rest();
    // Free GL objects (context must be current) and the library.
    void destroy();
    // Fill the per-frame constants every effect shares (palette, fire, quality) from the config.
    void fillCommon(drip::FrameInput& in, const config::SFire* fire = nullptr);

} DRIP_NS_END
