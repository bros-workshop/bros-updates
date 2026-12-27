// The kickflip state machine: one transition per monitor that is turning.
#pragma once

#include "globals.hpp"
#include "cube_renderer.hpp"
#include "wallpapers.hpp"
#include "walls.hpp"
#include "physics.hpp"
#include "hand.hpp"
#include "turn.hpp"

#include <hyprland/src/event/EventBus.hpp>
#include <hyprland/src/workspace/HLWorkspace.hpp>
#include <hyprland/src/helpers/time/Time.hpp>
#include <hyprland/src/render/Framebuffer.hpp>
#include <hyprland/src/render/SceneResources.hpp>

#include <vector>
#include <map>
#include <optional>
#include <unordered_map>
#include <vector>
#include <hyprland/src/managers/eventLoop/EventLoopTimer.hpp>
#include <hyprland/src/render/Context.hpp>

// everything of ours is hidden: hot-reloaded builds never bind to each other's symbols
#pragma GCC visibility push(hidden)

namespace kickflip KF_LOCAL {

    // Change tracking for a captured face: live faces are only re-rendered when something on them changed.
    // `epoch` is bumped by commit listeners on every surface the face shows (window surface trees, layer
    // surfaces); `sig` hashes what the compositor animates without commits (window geometry/alpha, layer set).
    struct SChangeTrack {
        SP<uint64_t>                     epoch = makeShared<uint64_t>(1);
        uint64_t                         capturedEpoch = 0, capturedSig = 0, capturedAlphaSig = 0, listenSig = 0;
        uint64_t                         pendingSig = 0, pendingAlphaSig = 0; // the state the next capture shows
        std::vector<CHyprSignalListener> listeners;
    };

    // what changed on a face since its last capture
    enum eChange : uint8_t {
        CHANGE_NONE  = 0,
        CHANGE_ALPHA = 1, // only window opacities (the focus fade of a switch)
        CHANGE_OTHER = 2, // content (surface commits), geometry, the set of windows/layers, layer fades
    };

    // its number, 0 for a named one
    inline int64_t workspaceNumber(const PHLWORKSPACEREF& ref) {
        const auto WS = ref.lock();
        return WS && WS->numberedID() ? (int64_t)*WS->numberedID() : 0;
    }

    struct SFace {
        PHLWORKSPACEREF          ws;
        int64_t                  number = workspaceNumber(ws); // kept: Hyprland destroys an empty workspace as it is left
        bool                     isNew = false; // virtual "new workspace" face past the last one (gesture + create_new)
        SP<Render::IFramebuffer> fb;
        uint64_t                 capturedFrame = 0; // 0 = never captured
        bool                     useSharedBackground = false; // selected by ensureCaptured, including cache hits
        bool                     everCaptured  = false;
        float                    seed          = 0.F;
        std::string              capturedWp;   // per-face wallpaper key of the last capture ("" = the real layer)
        SChangeTrack             track;
    };

    struct SLastActive {
        PHLWORKSPACEREF ws;
        int64_t         number = workspaceNumber(ws);
    };

    struct STransition {
        PHLMONITORREF             monitor;
        std::string               monitorName;
        turn::STurn               lastTurn; // the rider can still leave after the monitor is gone
        std::vector<SFace>        faces;
        double                   pos = 0, vel = 0; // faces, faces/s
        int                      target     = 0;
        double                   travelSign = 1.0;
        double                   startPos   = 0;
        int                      base       = 0; // strip index + base = the face's number in turn.hpp, kept across retargets
        // drag
        bool                      dragging   = false;
        bool                      hold       = false;   // this swipe holds the cube (hold_fingers)
        double                    holdAmt = 0, holdVel = 0; // smoothed 0..1 extra pull-back of a hold
        int                       dragWorkspace = 0; // active face when the gesture began
        double                    dragOrigin = 0, dragUnits = 0;
        physics::CVelocityTracker tracker;
        std::optional<hand::CFollow> hand;             // a hand in front of the camera drags it, not fingers
        double                    lastSampleT = 0;      // event clock (libinput ms / 1000)
        Time::steady_tp           lastSampleWall{};     // when that sample arrived
        // presence (zoom + effects), 0 at rest
        double                    k = 0, kVel = 0;
        double                    visualPos = 0;
        Time::steady_tp           started, lastStep;
        Time::steady_tp           watchFrom{};   // watchdog clock: (re)start, finger release, retarget
        uint64_t                  frames = 0;    // cube frames stepped by this transition
        // wrap: the strip is the monitor's closed ring (Hyprland's own m+1 cycle) - positions are unbounded and
        // strip index i shows faces[i mod N]
        bool                      wrap = false;
        // settle (round 3): a flip chained onto one still settling is critically damped; overshoot is measured
        bool                      chained = false;
        double                    maxPast = 0;        // faces past the target since the last release / retarget
        Time::steady_tp           releasedAt{};
        int                       swipeLogIdx = -1;   // the swipe record this settle belongs to
        double                    lastPostedPos = 1e9; // progress events: only when the position moved
        // ambient light (round 3): how long the cube has been held still
        double                    stillVis = 0;
        Time::steady_tp           stillSince{};
        Time::steady_tp           lastFrame{};   // last frame that stepped + captured (pacing)
        std::optional<Time::steady_tp> wakeAt;    // paced: damage the monitor at this time
        uint64_t                  frame = 0, stepsSinceDraw = 0;
        bool                      wasDrawn = false;
        // Before a keyboard carry, keep the departing face through the first part of the turn.
        SP<Render::IFramebuffer> carryBefore;
        int                      carryFrom = 0;
        // shared resources
        SP<Render::IFramebuffer>    bgFb; // wallpaper-only face (empty / destroyed / new workspaces, wallpaper backdrop)
        uint64_t                    bgFrame = 0;
        SChangeTrack                bgTrack;
        // isolated scene resources per wallpaper ("" = the real wallpaper layer, else a per-face image): the
        // scene's blur FB holds a finished pre-blur of that background (wallpaper + bottom layers minus excluded
        // ones) as of blurTrack's captured state, and later captures of faces with the same background reuse it
        struct SBlurSlot {
            SP<Render::CSceneResources> scene;
            bool                        blurValid = false;
            SChangeTrack                blurTrack;
        };
        std::map<std::string, SBlurSlot> blurSlots;
        // hand-off with per-face wallpapers: the wallpaper client's layer commits since the target became active
        SChangeTrack                wpTrack;
        uint64_t                    wpEpochAtSwitch = 0;
        Time::steady_tp             wpSwitchAt{};      // when the active workspace last changed
        bool                        wpWaiting = false;
        Time::steady_tp             wpWaitStart{};
        uint64_t                    wpLastEpoch = 0;   // the client's layer: last commit seen ...
        Time::steady_tp             wpLastChange{};    // ... and when (its crossfade is over once it is quiet)
        bool                        keyboard = false; // started by a workspace switch, not a swipe
        std::string                 origin;           // why it started (logs/status)
        // test pose (freeze)
        std::optional<double>       posePos, poseK;
    };

    class CKickflip {
      public:
        CKickflip();
        ~CKickflip();

        bool init(std::string& err); // GL context current
        void shutdown();             // PLUGIN_EXIT: drop everything (GL context made current inside)

        // events (all wrapped in try/catch by the caller)
        void onPreChecks(PHLMONITOR mon);
        void onRenderPre(PHLMONITOR mon);
        bool onRenderWorkspace(Render::CRenderContext& ctx, PHLMONITOR mon, PHLWORKSPACE ws, const Time::steady_tp& now); // true = drew the cube
        void onMonitorGone(PHLMONITOR mon);
        void onConfigReloaded();
        void onTimer();
        bool moveFocusedWindow(int direction);
        void renderEdgeDwell(Render::CRenderContext& ctx, const PHLMONITOR& mon, const Time::steady_tp& now) const;

        // gestures (from CKickflipGesture). gestureBegin returns false -> the stock gesture handles this swipe
        bool gestureBegin(uint32_t timeMs, uint32_t fingers);
        void gestureUpdate(double units, uint32_t timeMs);
        void gestureEnd(uint32_t timeMs, bool canceled);
        // the same drag from a hand in front of the camera; returns what the helper is told (ok, or no and why)
        std::string handCommand(const std::string& args);

        // drop every transition (each monitor ends on its target workspace, stock render takes over)
        void dropAll(const std::string& why);
        bool idle() const {
            return m_transitions.empty();
        }

        std::string status();
        std::string statusJson(); // hyprctl -j kickflip: the state other components read (topshelf's spaces widget)
        std::string testCommand(const std::string& args); // KICKFLIP_TEST=1 only

        CCubeRenderer& renderer() {
            return m_renderer;
        }
        CWalls& walls() {
            return m_walls;
        }
        void setWallsAvailable(bool ok) {
            m_wallsAvailable  = ok;
            m_walls.available = ok;
            m_walls.refresh();
        }

      private:
        std::vector<UP<STransition>>                                   m_transitions;
        std::unordered_map<const void*, SLastActive>                   m_lastActive; // monitor ptr -> last active workspace
        std::unordered_map<const void*, PHLMONITORREF>                 m_lastActiveMon;
        CCubeRenderer                                                  m_renderer;
        CWallpaperStore                                                m_wallpapers;
        CWalls                                                         m_walls{m_wallpapers};
        bool                                                           m_wallsAvailable = false;
        bool                                                           m_wallsNudge     = false;
        uint64_t                                                       m_wpEpoch = ~0ULL; // the list the store was filled for ...
        config::eFit                                                   m_wpFit{};         // ... its fit ...
        config::SColor                                                 m_wpBg{-1.F, -1.F, -1.F}; // ... and bar color
        std::unordered_map<const void*, Vector2D>                      m_wpSizes;         // monitor -> size decoded ahead for
        SP<CEventLoopTimer>                                            m_timer;
        PHLMONITORREF                                                  m_dragMonitor;

        struct SEdgeDwell {
            PHLMONITORREF    monitor;
            PHLWINDOWREF     window;
            PHLWORKSPACEREF  next;
            Time::steady_tp start;
            int             direction = 0;
        } m_edgeDwell;
        SP<CEventLoopTimer> m_edgeTimer;
        CHyprSignalListener m_dragMotion, m_dragEnded;

        void onWindowDragMotion();
        void cancelEdgeDwell();
        void initWindowDrag();
        void shutdownWindowDrag();
        void tickEdgeDwell();
        void damageEdge(const PHLMONITOR& mon, int direction) const;
        void carryWindow(const PHLMONITOR& mon, const PHLWORKSPACE& from, const PHLWORKSPACE& to, int direction);
        Time::steady_tp                                                m_backdropUsed{};
        uint64_t                                                       m_frameCounter = 0;
        double                                                         m_testPaceHz   = 0; // test only: pace at this rate instead of the refresh

        struct {
            uint64_t transitions = 0, keyboard = 0, gestures = 0, retargets = 0, captures = 0, captureFailures = 0, frames = 0, aborted = 0, watchdog = 0,
                     pacedFrames = 0, capturesSkipped = 0, alphaDeferred = 0, preBlurs = 0, blurReused = 0, handoffWaits = 0;
            double   maxDurationS = 0;
            std::string lastEnd;
        } m_stats;

        // test driver
        struct STestEvent {
            double   at = 0; // s after start
            int      kind = 0; // 0 begin, 1 update, 2 end
            double   dx   = 0;
            uint32_t fingers = 3;
        };
        std::vector<STestEvent> m_testEvents;
        size_t                  m_testIndex = 0;
        Time::steady_tp         m_testStart{};

        STransition*            find(const PHLMONITOR& mon);
        STransition*            create(const PHLMONITOR& mon, const std::string& origin);
        void                    end(STransition& t, const std::string& why, bool abort);
        void                    endAt(size_t i, const std::string& why, bool abort);
        void                    releaseResources(STransition& t);
        void                    armTimer(double seconds);

        void                    onWorkspaceSwitch(const PHLMONITOR& mon, const PHLWORKSPACE& from, const PHLWORKSPACE& to, int direction = 0, int64_t leftNumber = 0);
        bool                    canTurn(const PHLMONITOR& mon, std::string& why);
        bool                    ensureGL();
        bool                    m_glFailed = false;
        void                    warpStock(const PHLWORKSPACE& ws);
        std::vector<PHLWORKSPACE> order(const PHLMONITOR& mon);
        void                    step(STransition& t, const Time::steady_tp& now);
        void                    captureVisible(STransition& t);
        bool                    ensureCaptured(STransition& t, SFace& face, bool live);
        // what changed since tr's last capture (also keeps the commit listeners in sync); ws == nullptr: the
        // wallpaper face; backgroundOnly: just what the pre-blur sees (background + bottom layers, no windows)
        eChange                 faceChanged(const PHLMONITOR& mon, const PHLWORKSPACE& ws, SChangeTrack& tr, bool backgroundOnly = false);
        static void             markCaptured(SChangeTrack& tr, uint64_t epoch);
        std::string             faceWallpaper(const SFace& face) const; // per-face wallpaper path, "" = the real layer
        void                    refreshWallpapers();                    // option changed: drop + decode ahead
        void                    trackWallpaperLayer(STransition& t, const PHLMONITOR& mon); // hand-off: listen to the client's layer
        bool                    handoffWaits(STransition& t, const Time::steady_tp& now);
        // socket2 events for other components (topshelf): kickflip>>begin / progress / end - only while spinning
        void                    postBegin(STransition& t, const PHLWORKSPACE& from, const PHLWORKSPACE& to, int dir, bool wrapSeam, const char* source);
        void                    postEnd(STransition& t, const char* outcome);
        void                    postProgress(STransition& t);
        // the same turn for Little Bro, frame by frame and with the geometry (turn.hpp)
        void                    postTurn(STransition& t, const PHLMONITOR& mon, int flags) const;
        SP<Event::CEventBus::CCustomEvent> m_turnEvent;
        void                    armHandoff(STransition& t, const PHLMONITOR& mon);
        void                    commitTarget(STransition& t);
        int                     indexOf(const STransition& t, const PHLWORKSPACE& ws, int from, int dir) const;
        int                     faceIdx(const STransition& t, int i) const; // strip index -> faces[] index (mod N when wrapping)
        SFace&                  faceAt(STransition& t, int i) {
            return t.faces[faceIdx(t, i)];
        }
        int                     ringStepsTo(const STransition& t, const PHLWORKSPACE& ws, int from, int prefer) const; // wrap: shortest signed steps
        bool                    wrapFor(const PHLMONITOR& mon, size_t ringSize) const;

        // per-swipe record (hyprctl kickflip): what the fingers did and what the flick decided
        struct SSwipeLog {
            std::string when;
            uint32_t    fingers = 0;
            double      duration = 0, travel = 0, releasePos = 0;
            physics::SRelease       rel;
            physics::SFlickDecision dec;
            double                  carried = 0;        // the velocity the spring got (soft-clamped)
            double                  overshootDeg = -1, settleMs = -1; // filled in when it settled
            std::string             settle;
            int         from = 0;
            std::string preset;
            bool        canceled = false, wrap = false;
        };
        std::array<SSwipeLog, 8> m_swipeLog{};
        size_t                   m_swipeLogN = 0;
        double                   m_dragStartT = 0;
        uint32_t                 m_dragFingers = 0;
        void                    damage(STransition& t);
        void                    requestNextFrame(STransition& t);
        SCubeFrame              geometry(const STransition& t, const PHLMONITOR& mon, double& step) const;
        void                    renderOverlays(Render::CRenderContext& ctx, PHLMONITOR mon, const Time::steady_tp& now);
        void                    feedTest();
    };

    extern CKickflip* g_kf;
}

#pragma GCC visibility pop
