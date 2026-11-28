// Walls (round 3): native per-workspace wallpapers. When `wallpapers` is set and `walls` is on, every normal frame
// draws each visible workspace's own image as the monitor's background - in the same frame the workspace becomes
// visible, and every workspace carries its own picture through every transition (stock slide, swipe peeking, fade
// styles; the cube draws its faces itself). It replaces the wallpaper client's layer at the very spot Hyprland draws
// background layers, so the pre-blur blurs the right picture and the bottom layers (the cursor plasma) stay above.
// The wallpaper client (Noctalia) stays underneath as the fallback: any frame walls cannot draw completely (an image
// still decoding, a named workspace before any numbered one, HDR, mirror) is drawn by Hyprland as before.
//
// $HYPRBRO_STATE/kickflip/walls.json says "kickflip draws the wallpapers on this Hyprland instance" while walls is
// active: longboard's bro-sendd then stops switching Noctalia per workspace (it parks it on the current panel a few
// seconds later instead; see patches/send-walls-handoff.patch). Removed when walls turns off or the plugin unloads.
#pragma once

#include "globals.hpp"
#include "config.hpp"
#include "wallpapers.hpp"

#include <hyprland/src/helpers/time/Time.hpp>
#include <hyprland/src/render/Context.hpp>

#include <array>
#include <functional>
#include <string>
#include <unordered_map>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip KF_LOCAL {

    class CWalls {
      public:
        explicit CWalls(CWallpaperStore& store) : m_store(store) {}

        void init(); // PLUGIN_INIT: remember the instance + state dir (HYPRLAND_INSTANCE_SIGNATURE is gone by unload)
        // called (once per decode wait) when an image was still decoding: the owner damages the monitors a bit later
        std::function<void()> onDecodePending;
        // MONITOR scene background. true = walls drew it (Hyprland's own must not run this frame)
        bool drawBackground(Render::CRenderContext& ctx, const PHLMONITOR& mon, const Time::steady_tp& now, const PHLWORKSPACE& ws);
        bool activeOn(const PHLMONITOR& mon) const; // walls drew this monitor's last background
        // render.pre (before Hyprland gathers the frame's damage): this frame must repaint the whole monitor. Hyprland
        // damages only the windows while a workspace slides or fades (its background never moves) - walls' does: true
        // while a workspace of this monitor moves, and once more for the frame it lands in
        bool needsFullFrame(const PHLMONITOR& mon) const;
        bool wanted() const;                        // configured to draw (hook in, walls on, wallpapers set, plugin active)
        bool available = false;                     // the background hook is installed
        void refresh();                             // option change: flag file + damage every monitor
        bool pendingFrame();                        // an image was still decoding: ask for a frame soon
        void shutdown();                            // unload / inert: flag file away, damage
        std::string statusLine() const;
        // the image a monitor shows for a workspace ("" = nothing: Noctalia's layer); named workspaces keep the last
        // numbered one's picture on that monitor
        std::string pathFor(const PHLMONITOR& mon, const PHLWORKSPACE& ws);
        void        monitorGone(const PHLMONITOR& mon);

      private:
        struct SMon {
            std::string sticky;  // last numbered workspace's image on this monitor
            std::string lastSig; // what the last background showed (images, offsets, alphas)
            bool        active = false;
            std::string shown;   // the active workspace's image last frame (status)
            PHLWORKSPACEREF activeWs, prevWs; // the active workspace and the one before it ...
            std::string     activePath, prevPath; // ... and their pictures (the old one may be destroyed mid-slide)
            bool            rested = true; // the active workspace stood still since it became active (no slide-in running)
            bool            changed = false; // the last frame differed from the one before (something moved)
            uint64_t    frames = 0, blurDirties = 0;
            // frames walls wanted to draw but left to the client's layer: an image still decoding, a visible workspace
            // without a picture (a named one before any numbered one), an output walls does not draw (HDR, mirror)
            std::array<uint64_t, 3> fell{};
        };
        enum eFell : uint8_t { FELL_DECODING, FELL_NO_PICTURE, FELL_OUTPUT, FELL_NOT_WANTED };
        CWallpaperStore&                     m_store;
        std::unordered_map<const void*, SMon> m_mons;
        std::string                          m_instance, m_flagPath;
        bool                                 m_flagWritten = false;
        bool                                 m_pending     = false;
        uint64_t                             m_wsChanges   = 0;

        void writeFlag(bool want);
    };
}

#pragma GCC visibility pop
