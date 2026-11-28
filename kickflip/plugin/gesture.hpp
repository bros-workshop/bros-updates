// Touchpad integration without function hooks: every horizontal CWorkspaceSwipeGesture registered with
// Hyprland's gesture manager is wrapped in a CKickflipGesture, which drives the cube while kickflip is
// active and forwards the swipe to the original (stock slide) otherwise.
#pragma once

#include "globals.hpp"

#include <hyprland/src/managers/input/trackpad/gestures/ITrackpadGesture.hpp>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip KF_LOCAL {

    class CKickflipGesture : public ITrackpadGesture {
      public:
        explicit CKickflipGesture(UP<ITrackpadGesture>&& inner) : m_inner(std::move(inner)) {}
        virtual ~CKickflipGesture() = default;

        virtual void begin(const ITrackpadGesture::STrackpadGestureBegin& e) override;
        virtual void update(const ITrackpadGesture::STrackpadGestureUpdate& e) override;
        virtual void end(const ITrackpadGesture::STrackpadGestureEnd& e) override;
        virtual bool isDirectionSensitive() override;

        UP<ITrackpadGesture> m_inner;

      private:
        bool m_ours = false;
    };

    // wrap every horizontal workspace swipe gesture (idempotent; call after config reloads and on swipe begin)
    int wrapGestures();
    // put the originals back (PLUGIN_EXIT). Safe mid-swipe: the original then ignores the rest of it.
    int unwrapGestures();
}

#pragma GCC visibility pop
