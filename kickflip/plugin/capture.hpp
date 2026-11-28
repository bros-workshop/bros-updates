// Face capture: renders one workspace (or just the wallpaper) of a monitor into an offscreen framebuffer
// through Hyprland's own isolated-scene path. Must be called while no render context is active
// (render.pre / event handlers), with the EGL context current.
#pragma once

#include "globals.hpp"

#include <hyprland/src/render/Texture.hpp>

#include <hyprland/src/render/Framebuffer.hpp>
#include <hyprland/src/render/SceneResources.hpp>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip KF_LOCAL {

    struct SCaptureOptions {
        bool withTopLayers = false; // bar rides on the face
        bool feedback      = true;  // send frame callbacks to the captured surfaces (live faces keep animating)
        bool reuseBlur     = false; // the scene's blur FB still holds this transition's pre-blur: don't redo it
        // per-face wallpaper (round 2): drawn instead of the wallpaper client's layer, which shows the current one
        SP<Render::ITexture> wallpaper;
    };

    // ws == nullptr: wallpaper + bottom layers only (an empty face). Allocates/resizes fb as needed.
    // scene: isolated scene resources (blur scratch), created on first use and reused.
    bool captureFace(PHLMONITOR mon, PHLWORKSPACE ws, SP<Render::IFramebuffer>& fb, SP<Render::CSceneResources>& scene, const SCaptureOptions& o, std::string& err);

    // GL texture of a captured fb (0 if none)
    unsigned faceTexture(const SP<Render::IFramebuffer>& fb);
}

#pragma GCC visibility pop
