// Turns a followed hand into the few things it can mean.
//
//   Show    an open palm, facing the camera, upright and still for half a second. Big Bro reads this as "stop".
//   Swipe   the whole open hand moves sideways, quickly. Once it is plain that this is a swipe, the cube goes with the
//           hand. Far enough across, it has turned. A hand that stops short, comes back, closes or gets lost puts it back.
//
// A hand that swiped has to come back for the next one. On its way back it turns nothing, until it is past where the swipe
// began or has rested where it is.
#pragma once

#include "hands.hpp"

namespace highfive {

    // Smooths a slow hand a lot and a fast one hardly at all (Casiez, Roussel and Vogel's 1 euro filter).
    class Calm {
      public:
        Calm(double slowest, double eager) : m_slowest(slowest), m_eager(eager) {}
        double step(double x, double t);
        void   clear() { m_set = false; }

      private:
        double m_slowest, m_eager, m_x = 0, m_v = 0, m_raw = 0, m_t = 0;
        bool   m_set = false;
    };

    struct Shape { // what the joints say, free of distance and of which hand it is
        double x, y;     // the middle of the palm, in pixels
        double gap;      // thumb tip to index fingertip, in palms
        double meter;    // pixels in one meter at the hand's distance
        double straight; // how many of the other three fingers and the index are straight, 0 to 4
        double facing;   // 1 the palm faces the camera, -1 its back does
        double tilt;     // degrees from upright
        std::array<double, 3> normal; // the way the palm looks, or its back for a left hand
        double inside;   // meters from the middle of the palm to the nearest side of the picture
    };
    Shape shapeOf(const Hand& hand);

    struct Event {
        enum Kind { NONE, SHOW, PICK, MOVE, DROP, CANCEL };
        Kind        kind = NONE;
        double      side = 0;  // how far the cube has turned, 1 is one side, to the person's right
        const char* why  = ""; // CANCEL: gone, jumped, long, short, back, closed, unlike, stopped
    };

    class Gestures {
      public:
        // `reach` is how many centimeters a hand swipes for one side of the cube.
        explicit Gestures(double reach = 18) : m_reach(reach / 100) {}
        // One picture's result, with the time it was taken in seconds. At most one event comes back.
        Event see(const std::optional<Hand>& hand, double t);
        // Whatever is held goes back.
        Event stop();
        bool  holding() const { return m_held != 0; }
        // Somebody means the camera: a swipe, or an open palm that rests.
        bool  raised() const { return m_held || (m_stillFrom >= 0 && m_seen - m_stillFrom > 0.3); }
        // How many of the camera's pictures to look at: every one while a hand is open or moving, every second one while it is
        // only there, every fourth one while nobody's hand is.
        int   every() const { return m_held || m_open || m_way ? 1 : m_here ? 2 : 4; }

      private:
        Event  cancel(const char* why);
        Event  end(const Event& e);
        void   arrives(const Shape& s, double t);
        void   follow(const Shape& s, double t, double dx, double dy, bool sharp);
        double from(double t) const;
        bool   begins(double t) const;
        bool   likely() const;

        const double m_reach;
        // The hand: when it was last seen, where its palm is in meters (to the person's right, and down), how fast it goes.
        double m_seen = -9, m_lastX = 0, m_lastY = 0, m_meter = 0, m_x = 0, m_y = 0, m_vx = 0, m_vy = 0;
        double m_moves = 0; // the same speed, slower to settle: for the hand that has to be still
        bool   m_here = false, m_open = false, m_shown = false;
        double m_restFrom = -1, m_stillFrom = -1, m_calmFrom = -1;
        double m_stray = 0, m_astray = 0; // how far it went here and there since it last paused, and how far when this movement began
        bool   m_rising = false;          // it has only come up so far
        // This movement sideways: 1 to the right, -1 to the left, 0 resting. Where it began, how far it got, its pictures and how many of them show an open hand. Spent: it has had its
        // say, or its beginning was missed.
        int    m_way = 0, m_pictures = 0, m_opens = 0;
        double m_x0 = 0, m_y0 = 0, m_far = 0, m_top = 0, m_before = 0, m_meter0 = 1, m_facing = 0;
        double m_right = -1; // how sure it is a right hand
        Shape  m_first{}, m_still{}, m_look{}; // the hand when it began, when it last rested, and in the last picture that showed its fingers
        bool   m_spent = true;
        // The swipe that holds the cube: its way, where it counts from, how far it got.
        int    m_held = 0;
        double m_from = 0, m_got = 0, m_heldAt = 0;
        // The one before it: its way, where it began, when it ended, and whether it turned the cube.
        int    m_last = 0;
        double m_home = 0, m_endedAt = 0;
        bool   m_turned = false;
        Calm   m_calm{6, 10}, m_speedX{8, 0}, m_speedY{8, 0}, m_restX{3, 0}, m_restY{3, 0};
    };
}
