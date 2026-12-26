#include "gestures.hpp"

#include <algorithm>
#include <cmath>

namespace highfive {
    namespace {
        // Every number a hand is judged by. Times in seconds, distances in meters, speeds in meters a second.
        constexpr double STILL = 0.50, STILL_SPEED = 0.12;       // a show: slower than this for this long. A wave with a moment's rest in it is none
        constexpr double FACING = 0.75, UPRIGHT = 38;            // and its palm toward the camera, at most this far from upright, the thumb out
        constexpr double SETS_OFF = 0.15;                        // faster than this it is going somewhere
        constexpr double STOPPED = 0.05;                         // slower than that for this long, it has stopped
        constexpr double CLEAR = 0.10;                           // a swipe holds the cube from here on,
        constexpr double FAST = 0.60;                            // when it has been this fast, and still goes half as fast
        constexpr double SWIPE_FACING = 0.55, SWIPE_TILT = 60;   // its palm may turn and lean more than a show's,
        constexpr double SWIPE_STRAIGHT = 2.5, SPREAD = 0.60;     // but the hand is open, the thumb away from the fingertips,
        constexpr double SWIPE_OPEN = 0.60;                      // in this share of its fast pictures
        constexpr double LEAN = 15, SWING = 200, AGAINST = 8;    // an arm that swings leans the hand the way it goes, more the farther it is, never the other way
        // Small things that a swipe seldom does and talking hands do all the time. Each of these much is one doubt; this many are too many.
        constexpr double AWAY = 0.10;                            // the palm looks past the camera (0 straight at it, 1 sideways), on average
        constexpr double SLOPE = 0.10;                           // it goes up or down, as a share of its way
        constexpr double TURNS = 20;                             // the palm turns while it goes, in degrees
        constexpr double DEPTH = 0.05;                           // it goes nearer or farther, as a share of its distance
        constexpr double DOUBTS = 6.5;
        constexpr double STRAY = 0.04;                           // a hand that has been going here and there, farther than this,
        constexpr double PAUSE = 0.50;                           // rests this long before a swipe counts: this is what a wave and talking hands do not do
        constexpr double STOPS = 0.50, AROUND = 0.75;            // how far the cube has to be when the hand stops, and when it turns around
        constexpr double BACK = 0.015;                           // it came back by this much
        constexpr double SETTLED = 0.80;                         // rested this long, the next swipe may go either way
        constexpr double ANEW = 0.70;                            // away for this long, it comes back with a clean slate
        constexpr double SLOWER = 0.70;                          // a hand that tries again comes back slower than it swipes. A wave does not
        constexpr double AGAIN = 4;                              // how long a swipe is remembered
        constexpr double INSIDE = 0.045;                         // the palm's middle is this far inside the picture, or the fingers may not be
        constexpr double BLINK = 0.21;                           // a hand can be missed this long without being let go: a fast one is a blur
        constexpr double JUMP = 0.10, FASTEST = 2.0;             // farther than this, and what a hand can do in the time, is another hand
        constexpr double SHARP = 0.80;                           // how sure the model has to be before its fingers are believed
        constexpr double DOUBTFUL = 0.30;                        // or this far from being the hand it was
        constexpr double LONGEST = 1.6;                          // no swipe takes longer

        double gapOf(const Mark& a, const Mark& b) {
            return std::sqrt((a.x - b.x) * (a.x - b.x) + (a.y - b.y) * (a.y - b.y) + (a.z - b.z) * (a.z - b.z));
        }
    }

    double Calm::step(double x, double t) {
        const auto keep = [](double hz, double dt) { return 1 / (1 + 1 / (2 * 3.14159265 * hz * dt)); };
        if (!m_set) {
            m_set = true;
            m_x = m_raw = x;
            m_v         = 0;
            m_t         = t;
            return x;
        }
        const double dt = std::clamp(t - m_t, 0.001, 0.2);
        m_v += keep(2.5, dt) * ((x - m_raw) / dt - m_v);
        m_raw = x;
        m_t   = t;
        return m_x += keep(m_slowest + m_eager * std::fabs(m_v), dt) * (x - m_x);
    }

    Shape shapeOf(const Hand& hand) {
        Shape       s{};
        const auto& a = hand.at;
        const auto& b = hand.bones;
        // Pixels and meters describe the same joints, so their spread gives the scale at the hand's distance.
        double ax = 0, ay = 0, bx = 0, by = 0, as = 0, bs = 0;
        for (int i = 0; i < 21; ++i) {
            ax += a[i].x / 21;
            ay += a[i].y / 21;
            bx += b[i].x / 21;
            by += b[i].y / 21;
        }
        for (int i = 0; i < 21; ++i) {
            as += (a[i].x - ax) * (a[i].x - ax) + (a[i].y - ay) * (a[i].y - ay);
            bs += (b[i].x - bx) * (b[i].x - bx) + (b[i].y - by) * (b[i].y - by);
        }
        s.meter = std::sqrt(as / std::max(bs, 1e-9));
        for (int i : {0, 5, 9, 13, 17}) {
            s.x += a[i].x / 5;
            s.y += a[i].y / 5;
        }
        s.gap    = std::hypot(a[4].x - a[8].x, a[4].y - a[8].y) / std::max(gapOf(b[0], b[9]) * s.meter, 1.0);
        s.inside = hand.edge / std::max(s.meter, 1.0);
        const auto flat = [&](int i, int j) { return std::hypot((double)a[i].x - a[j].x, (double)a[i].y - a[j].y); };
        for (int f = 5; f < 21; f += 4)
            s.straight += std::clamp((flat(0, f + 3) / std::max(flat(0, f + 1), 1.0) - 1.02) / 0.16, 0.0, 1.0);
        // The palm's own direction: across it (little finger to index) times along it (wrist to middle finger).
        const Mark   u{b[5].x - b[17].x, b[5].y - b[17].y, b[5].z - b[17].z}, v{b[9].x - b[0].x, b[9].y - b[0].y, b[9].z - b[0].z};
        const double nx = u.y * v.z - u.z * v.y, ny = u.z * v.x - u.x * v.z, nz = u.x * v.y - u.y * v.x;
        const double n  = std::max(std::sqrt(nx * nx + ny * ny + nz * nz), 1e-9);
        s.normal        = {nx / n, ny / n, nz / n};
        s.facing        = -s.normal[2] * (hand.right > 0.5f ? 1 : -1);
        s.tilt          = std::atan2(v.x, -v.y) * 57.29578;
        return s;
    }

    Event Gestures::end(const Event& e) {
        m_last    = m_held;
        m_home    = m_x0;
        m_endedAt = m_seen;
        m_turned  = e.kind == Event::DROP;
        m_held    = 0;
        m_spent   = m_way != 0; // the rest of this movement is no new one
        return e;
    }

    Event Gestures::cancel(const char* why) {
        return m_held ? end({Event::CANCEL, 0, why}) : Event{};
    }

    Event Gestures::stop() {
        m_stillFrom = -1;
        return cancel("stopped");
    }

    void Gestures::arrives(const Shape& s, double t) {
        m_here  = true;
        m_shown = false;
        m_meter = s.meter;
        m_x = m_far = -s.x / s.meter;
        m_y         = s.y / s.meter;
        m_vx = m_vy = 0;
        if (m_rising = t - m_seen > ANEW; m_rising)
            m_stray = 0; // or else it only waved its way out of the picture and back
        m_way                  = 0;
        m_spent                = true;
        m_right                = -1;
        m_still = m_look       = {};
        m_restFrom = m_stillFrom = m_calmFrom = -1;
        m_speedX.clear();
        m_speedY.clear();
        m_restX.clear();
        m_restY.clear();
        m_moves = 0;
    }

    // Keeps the current movement: where it set off or turned around, and how fast it got.
    void Gestures::follow(const Shape& s, double t, double dx, double dy, bool sharp) {
        const int way = m_vx > SETS_OFF ? 1 : m_vx < -SETS_OFF ? -1 : 0;
        if (way && way != m_way) {
            m_spent  = m_spent && !m_way; // turning around is a beginning, and so is setting off from a rest
            m_astray = m_stray;
            m_before = m_top;
            m_top    = 0;
            m_x0     = m_far;
            m_y0     = m_y;
            m_first  = m_way || !m_still.meter ? m_look : m_still;
            m_meter0 = m_meter;
            m_facing = 0;
            m_way    = way;
            m_pictures = m_opens = 0;
        }
        if (way)
            m_restFrom = -1;
        else {
            if (m_restFrom < 0)
                m_restFrom = t;
            const double rest = t - m_restFrom;
            if (rest > STOPPED) {
                m_way   = 0;
                m_spent = false;
            }
            if (rest > SETTLED)
                m_last = 0;
        }
        m_top = std::max(m_top, std::fabs(m_vx));
        if (!m_way && sharp && m_open)
            m_still = s;
        if (!m_way || m_way * (m_x - m_far) > 0)
            m_far = m_x;
        if (m_calmFrom < 0 || std::hypot(m_vx, m_vy) > SETS_OFF) {
            m_calmFrom = t;
            m_rising   = m_rising && m_vy <= 0; // a hand that comes up is not wandering
            m_stray += std::hypot(dx, m_rising ? 0 : dy);
        } else if (t - m_calmFrom > PAUSE) {
            m_stray  = 0;
            m_rising = false;
        }
        if (sharp && std::fabs(m_vx) > FAST) { // a loose hand may still open on the way
            ++m_pictures;
            m_opens += m_open;
            m_facing += s.facing;
        }
    }

    // Where this movement counts from. A hand on its way back counts from where the last swipe began.
    double Gestures::from(double t) const {
        if (!m_last || m_way != -m_last || t - m_endedAt > AGAIN)
            return m_x0;
        return m_way > 0 ? std::max(m_x0, m_home) : std::min(m_x0, m_home);
    }

    // Whether this movement is a swipe by now.
    bool Gestures::begins(double t) const {
        return m_way && !m_spent && m_top > FAST && std::fabs(m_vx) > FAST / 2 && m_open && m_opens >= SWIPE_OPEN * m_pictures && m_way * (m_x - from(t)) > CLEAR && likely() &&
            (m_astray < STRAY || (m_way == m_last && t - m_endedAt < AGAIN && (m_turned || m_before < SLOWER * m_top)));
    }

    // Whether it goes the way a swipe does.
    bool Gestures::likely() const {
        const double lean = m_way * (m_look.tilt - m_first.tilt), went = std::fabs(m_x - m_x0);
        const double same = m_first.normal[0] * m_look.normal[0] + m_first.normal[1] * m_look.normal[1] + m_first.normal[2] * m_look.normal[2];
        const double away = 1 - (m_first.facing + m_facing) / (1 + m_pictures), slope = std::fabs((m_y - m_y0) / (m_x - m_x0));
        const double turn = std::acos(std::clamp(same, -1.0, 1.0)) * 57.29578, depth = std::fabs(m_meter / m_meter0 - 1);
        return lean > -LEAN - SWING * went && lean < AGAINST && away / AWAY + slope / SLOPE + turn / TURNS + depth / DEPTH < DOUBTS;
    }

    Event Gestures::see(const std::optional<Hand>& hand, double t) {
        const Shape s = hand ? shapeOf(*hand) : Shape{};
        // Half out of the picture the fingers cannot be read: the same as not seen.
        if (!hand || (m_held && s.inside < INSIDE)) {
            if (!m_here || t - m_seen <= BLINK)
                return {};
            m_here      = false;
            m_open      = false;
            m_stillFrom = -1;
            return cancel("gone");
        }
        Event  gone;
        double dx = 0, dy = 0;
        if (m_here) {
            const double dt = std::max(t - m_seen, 0.001);
            dx              = (m_lastX - s.x) / m_meter;
            dy              = (s.y - m_lastY) / m_meter;
            m_here          = std::hypot(dx, dy) < JUMP + FASTEST * dt;
            if (m_here) {
                m_meter += 0.4 * (s.meter - m_meter);
                m_x += dx;
                m_y += dy;
                m_vx = m_speedX.step(dx / dt, t);
                m_vy = m_speedY.step(dy / dt, t);
                m_moves = std::hypot(m_restX.step(dx / dt, t), m_restY.step(dy / dt, t));
            } else
                gone = cancel("jumped"); // that is another hand
        }
        if (!m_here) {
            arrives(s, t);
            dx = dy = 0;
        }
        m_right += (m_right < 0 ? 1 : 0.2) * (hand->right - m_right);
        m_seen  = t;
        m_lastX = s.x;
        m_lastY = s.y;
        // A blur has a place but no fingers to go by. A picture that is no longer sure which hand this is has none either.
        const bool sharp = hand->sure > SHARP && std::fabs(hand->right - m_right) < DOUBTFUL;
        if (sharp || !m_look.meter)
            m_look = s;
        if (sharp)
            m_open = s.straight > SWIPE_STRAIGHT && s.gap > SPREAD && s.facing > SWIPE_FACING && std::fabs(s.tilt) < SWIPE_TILT;
        follow(s, t, dx, dy, sharp);
        if (gone.kind != Event::NONE)
            return gone;

        if (m_held) {
            // The cube goes no farther back than the hand's farthest point. A hand that stops past half way has turned it. One
            // that turns around has to have come farther, or every wave would do.
            const double far = m_held * (m_x - m_from);
            m_got            = std::max(m_got, far);
            const double side = std::max(0.0, m_got - CLEAR) / (m_reach - CLEAR);
            const bool   over = m_way != m_held || m_got - far > BACK;
            if (!over && m_opens < SWIPE_OPEN * m_pictures)
                return cancel("closed");
            if (!over && !likely()) // forgiving one odd picture saves 1 swipe in 500, for a third more turns nobody meant
                return cancel("unlike");
            if (side >= 1 || (over && side >= (m_way ? AROUND : STOPS)))
                return end({Event::DROP, m_held * side, ""});
            if (over)
                return cancel(m_way ? "back" : "short");
            if (t - m_heldAt > LONGEST)
                return cancel("long");
            return {Event::MOVE, m_held * m_calm.step(side, t), ""};
        }
        if (begins(t)) {
            m_from   = from(t);
            m_held   = m_way;
            m_got    = 0;
            m_heldAt = t;
            m_shown  = true; // the open hand at the end of a swipe is no "stop"
            m_calm.clear();
            m_calm.step(0, t);
            return {Event::PICK, 0, ""};
        }

        if (s.inside > INSIDE && s.straight > 3.2 && s.gap > SPREAD && s.facing > FACING && std::fabs(s.tilt) < UPRIGHT) {
            if (m_moves > STILL_SPEED)
                m_stillFrom = -1;
            else if (m_stillFrom < 0)
                m_stillFrom = t;
        } else {
            m_stillFrom = -1;
            if (s.straight < 2)
                m_shown = false; // a closed hand may show again
        }
        if (m_shown || m_stillFrom < 0 || t - m_stillFrom < STILL)
            return {};
        m_shown = true;
        return {Event::SHOW, 0, ""};
    }
}
