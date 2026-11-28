#include "gesture.hpp"
#include "access.hpp"
#include "manager.hpp"

#include <hyprland/src/config/ConfigValue.hpp>

#include <cstring>
#include <typeinfo>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip {

    namespace {
        bool isWorkspaceSwipe(ITrackpadGesture* g) {
            // compare the mangled type name: no link-time dependency on Hyprland's typeinfo objects
            return g && std::strcmp(typeid(*g).name(), "22CWorkspaceSwipeGesture") == 0;
        }

        double swipeUnits(ITrackpadGesture& self, const ITrackpadGesture::STrackpadGestureUpdate& e) {
            static auto PINVERT = CConfigValue<Config::INTEGER>("gestures:workspace_swipe_invert");
            const float DELTA   = self.distance(e);
            return (PINVERT.good() && *PINVERT) ? -DELTA : DELTA;
        }
    }

    void CKickflipGesture::begin(const ITrackpadGesture::STrackpadGestureBegin& e) {
        ITrackpadGesture::begin(e); // scale for distance()
        m_ours = false;
        try {
            if (g_kf && isActive() && e.swipe)
                m_ours = g_kf->gestureBegin(e.swipe->timeMs, e.swipe->fingers);
        } catch (const std::exception& ex) {
            goInert(std::string("exception at swipe begin: ") + ex.what());
            m_ours = false;
        } catch (...) {
            goInert("unknown exception at swipe begin");
            m_ours = false;
        }
        if (!m_ours && m_inner)
            m_inner->begin(e);
    }

    void CKickflipGesture::update(const ITrackpadGesture::STrackpadGestureUpdate& e) {
        if (!m_ours) {
            if (m_inner)
                m_inner->update(e);
            return;
        }
        try {
            if (g_kf && isActive() && e.swipe)
                g_kf->gestureUpdate(swipeUnits(*this, e), e.swipe->timeMs);
        } catch (const std::exception& ex) { goInert(std::string("exception at swipe update: ") + ex.what()); } catch (...) {
            goInert("unknown exception at swipe update");
        }
    }

    void CKickflipGesture::end(const ITrackpadGesture::STrackpadGestureEnd& e) {
        if (!m_ours) {
            if (m_inner)
                m_inner->end(e);
            return;
        }
        m_ours = false;
        try {
            if (g_kf && isActive())
                // `cancelled` is Hyprland's own spelling (IPointer::SSwipeEndEvent): an external API name, kept
                g_kf->gestureEnd(e.swipe ? e.swipe->timeMs : 0, e.swipe ? e.swipe->cancelled : true);
        } catch (const std::exception& ex) { goInert(std::string("exception at swipe end: ") + ex.what()); } catch (...) {
            goInert("unknown exception at swipe end");
        }
    }

    bool CKickflipGesture::isDirectionSensitive() {
        return m_inner ? m_inner->isDirectionSensitive() : true;
    }

    int wrapGestures() {
        int n = 0;
        access::forEachGestureSlot([&n](UP<ITrackpadGesture>& slot, eTrackpadGestureDirection dir) {
            if (!slot || dynamic_cast<CKickflipGesture*>(slot.get()))
                return;
            if (dir != TRACKPAD_GESTURE_DIR_HORIZONTAL || !isWorkspaceSwipe(slot.get()))
                return;
            UP<ITrackpadGesture> wrapper = makeUnique<CKickflipGesture>(std::move(slot));
            slot                         = std::move(wrapper);
            ++n;
        });
        return n;
    }

    int unwrapGestures() {
        int n = 0;
        access::forEachGestureSlot([&n](UP<ITrackpadGesture>& slot, eTrackpadGestureDirection) {
            auto* kf = slot ? dynamic_cast<CKickflipGesture*>(slot.get()) : nullptr;
            if (!kf)
                return;
            UP<ITrackpadGesture> inner = std::move(kf->m_inner);
            slot                       = std::move(inner); // destroys the wrapper (our code is still mapped)
            ++n;
        });
        return n;
    }
}

#pragma GCC visibility pop
