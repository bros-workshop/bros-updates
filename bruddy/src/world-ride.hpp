#pragma once
// Little Bro on a turning cube: where his shoes are and how he is drawn, as a pure function of the cube's own motion.
// No Hyprland here, so test/ride.cpp can exercise it.

#include "../../kickflip/plugin/turn.hpp"

#include <algorithm>
#include <cstdint>
#include <deque>
#include <format>
#include <optional>
#include <string>
#include <vector>

// Hidden like the Kickflip types it is made of.
#pragma GCC visibility push(hidden)

namespace bruddy {

using kickflip::turn::STurn;
using kickflip::turn::SSpot;

// Which displays turn without him. He only joins a turn at its start, and every display turns by itself: one that began
// earlier, or ends earlier, says nothing about his own.
template <typename Display>
class Elsewhere {
  public:
    // Every frame of every display's cube comes by here. True while he can go along with this one.
    bool joins(const Display& display, bool turning, bool there) {
        std::erase_if(without, [&](const auto& other) { return !other || (!turning && other == display); });
        if (!turning || std::ranges::contains(without, display)) return false;
        if (!there) without.push_back(display);
        return there;
    }
    void clear() { without.clear(); }

  private:
    std::vector<Display> without;
};

class Ride {
  public:
    enum class Move : uint8_t { none, flip, step, hop };

    static constexpr double leanMost = 20 * std::numbers::pi / 180; // as his face is about to go edge-on
    static constexpr double quiet = 90;    // seconds without a switch before he does the whole trick again
    static constexpr double longest = .62; // a slow settle keeps him on the old face first instead of floating
    static constexpr double least = .12;   // less time than this in the air is a jerk, not a step

    // A look round the corner. Speeds are faces per second and lengths are his own height.
    static constexpr double slow = .5, quick = .9; // slower than one starts a look, faster than the other ends it
    static constexpr double corner = 20./96;       // his shoes from the edge while he looks
    static constexpr double inside = .6;           // and once he is round it
    static constexpr double stride = 30./96, pace = .17;
    static constexpr int most = 6;                 // steps to the corner; from further away he only leans
    static constexpr double round = .2, last = .1; // his face has this much left when he steps round
    static constexpr double enough = .9;           // seconds: he looks first, if the cube leaves him the time
    static constexpr double back = .04;            // faces: less than this the other way is an unsteady hand

    struct Point { double x = 0, y = 0; };

    // How to draw him this frame, in monitor pixels. `side` > 0 keeps what is left of `edge`, < 0 what is right of it.
    // What is past his corner lies on the next face by `fold`, 0 to 1.
    struct Look {
        SSpot shoes;
        double lean = 0, edge = 0, fold = 0, crease = 0;
        int side = 0;
        bool visible = true;
    };

    bool calm = false;      // reduced motion: no lean, no trick, one step across
    double size = 72;       // his height in monitor pixels
    double unit = 1;        // monitor pixels to a logical one, for what the worker is told

    bool active() const { return on; }
    bool moving() const { return move != Move::none; }
    double starts() const { return began; }
    double ends() const { return lands; }
    int home_page() const { return home-base; } // where he stands: not 0 once he has stepped round
    int page() const { return goal-base; } // the page he is going to, counted from the one he last landed on

    // One frame of the cube; `stand` is where his shoes are on the glass when the turn begins. Returns what the worker
    // has to know: begin | side W | peek W DX FROM TO STEPS | lean W | in DX FROM TO STEPS | round W X FROM TO |
    // go MOVE W | back | away | over settled|aborted.
    std::vector<std::string> frame(const STurn& next, const Point& stand, double now) {
        using namespace kickflip::turn;
        std::vector<std::string> news;
        if (!next.is(TURNING)) {
            if (on) {
                if (next.target != first) switched = now;
                news.push_back(next.is(SETTLED) ? "over settled" : "over aborted");
            }
            on = false;
            move = Move::none;
            return news;
        }
        const int before = turn.target;
        turn = next;
        if (!on) {
            on = true;
            first = int(std::lround(next.visual));
            settle(first, stand);
            braced.reset();
            move = Move::none;
            missed = released = false;
            trail.clear();
            turned = now;
            news.push_back("begin");
        } else if (moving() && now >= lands) {
            // Down. From here he stands on the new face, and a cube grabbed again takes him along like the last one.
            if (landing) settle(goal, *landing);
            else missed = true, hold.to(0, now);
            move = Move::none;
        }
        if (next.is(DRAGGING)) {
            released = false;
            feel(now);
            const double off = next.visual-home;
            const int side = off > .012 ? 1 : off < -.012 ? -1 : 0;
            // Once round a corner he looks ahead, and back at it only when the cube goes back.
            if (side && side != way && !moving() && (!across || heading == side)) {
                way = side;
                across = false;
                turned = now;
                news.push_back(way > 0 ? "side 1" : "side -1");
            }
            if (side == way && !peeking) upright.to(0, now);
            if (!moving() && !missed && braced && !calm) around(news, now);
            return news;
        }
        if (released && next.target == before) return news;
        released = true;
        const double all = settlesIn(next);
        if (next.target == (moving() ? goal : home)) {
            if (moving()) return news;
            if (peeking || astray(now)) retreat(news, now, now+all);
            if (home == base) news.push_back("back");
            return news;
        }
        if (moving() || missed || std::abs(next.target-home) != 1) {
            // More than one face, or he is still in the air: he goes with the face he is on.
            missed = true;
            hold.to(0, now);
            news.push_back("away");
            return news;
        }
        goal = next.target;
        way = goal > home ? 1 : -1;
        began = now+std::max(0., all-longest);
        lands = now+all;
        // The whole trick needs the corner still ahead of him and a quiet stretch behind him, and is not for going home.
        // With a mitten on it he can jump off it however far round it is.
        const bool ahead = hold.target > 0 || showing(next, home) > .15;
        move = next.is(KEYBOARD) ? (calm ? Move::step : Move::hop)
             : ahead && !calm && goal != base && now-switched >= quiet ? Move::flip : Move::step;
        walk = still(walk.at(now));
        peeking = false;
        fold.to(0, now, .1);
        news.push_back(std::string("go ")+(move == Move::flip ? "flip" : move == Move::hop ? "hop" : "step")+
                       (way > 0 ? " 1" : " -1"));
        return news;
    }

    // The worker knows him: his shoes are planted, so he may lean.
    void plant(double now) {
        if (on && !braced) braced = now;
    }

    // The spot the awareness map gave on the new face. False: too late, he goes with the old one.
    bool land(const Point& to, double now) {
        if (!on || !moving() || landing || lands-now < least) return false;
        landing = to;
        known = std::max(now, began);
        margin = kept(now);
        return true;
    }

    // No spot on the new face: he stays on the old one and leaves with it.
    void stay(double now) {
        if (landing) return;
        missed = true;
        hold.to(0, now);
        move = Move::none;
    }

    Look look(double now) const {
        using namespace kickflip::turn;
        Look out;
        const int toward = turn.visual > home ? 1 : turn.visual < home ? -1 : way < 0 ? -1 : 1;
        const double left = showing(turn, home);
        // Once his face is edge-on his shoes are at the corner itself.
        const auto edge = project(turn, home+toward, toward > 0 ? 0 : turn.w, spot.y);
        SSpot at = left > 0 ? mix(project(turn, home, walk.at(now), spot.y), edge, 1-ramp(left/.25)) : edge;
        if (now < step.ends) {
            const double s = ramp((now-step.began)/(step.ends-step.began));
            at = mix(project(turn, step.face, step.x, spot.y), at, s);
            at.y -= .32*size*s*(1-s)*at.scale;
        }
        const double angle = std::abs(turn.angle(home));
        double lean = braced && !calm ? toward*leanMost*std::clamp(angle/std::max(.01, angle+left), 0., 1.)*
                                            ramp((now-*braced)/.1)*(1-upright.at(now)) : 0;
        double keep = kept(now);
        if (moving()) {
            const double u = std::clamp((now-began)/std::max(.001, lands-began), 0., 1.);
            if (landing) {
                const double s = std::clamp((now-known)/std::max(.001, lands-known), 0., 1.);
                at = mix(at, project(turn, goal, landing->x, landing->y), s);
                keep = std::lerp(margin, turn.w, ramp((now-known)/.07));
            }
            // Without a spot he only pops, and comes back down on the face he is leaving with.
            const double up = 4*u*(1-u)*(landing || u < .5 ? 1 : std::max(0., 1-(u-.5)*4));
            at.y -= rise()*up*at.scale;
            lean *= 1-ramp((now-began)/.12);
        }
        out.shoes = at;
        out.lean = lean;
        out.visible = keep > -size;
        out.side = keep >= turn.w ? 0 : toward;
        out.edge = edge.x+toward*keep;
        out.fold = fold.at(now);
        out.crease = bent ? project(turn, bent->face, bent->way > 0 ? turn.w : 0, spot.y).x : 0;
        return out;
    }

    // Where a point of his picture is on the glass. Past the corner it lies on the face that is coming round, like the
    // rest of what is there.
    Point drape(const Point& p, const Look& look) const {
        using namespace kickflip::turn;
        const double past = bent ? (p.x-look.crease)*bent->way : 0;
        if (look.fold <= 0 || past <= 0) return p;
        const double scale = project(turn, bent->face, bent->way > 0 ? turn.w : 0, spot.y).scale;
        const auto there = project(turn, bent->face+bent->way, bent->way > 0 ? past/scale : turn.w-past/scale,
                                   turn.h/2+(p.y-turn.h/2)/scale);
        return {std::lerp(p.x, there.x, look.fold), std::lerp(p.y, there.y, look.fold)};
    }

  private:
    static double ramp(double x) {
        x = std::clamp(x, 0., 1.);
        return x*x*(3-2*x);
    }
    static SSpot mix(const SSpot& a, const SSpot& b, double t) {
        return {std::lerp(a.x, b.x, t), std::lerp(a.y, b.y, t), std::lerp(a.scale, b.scale, t)};
    }

    // Along his face, one shoe after the other. figure/beats.py places the shoes with the same curve.
    struct Walk {
        double from = 0, target = 0, began = 0, ends = 0;
        int steps = 0;
        double at(double now) const {
            if (now >= ends || !steps) return target;
            const double u = std::max(0., (now-began)/(ends-began))*steps, k = std::floor(u);
            return std::lerp(from, target, (k+ramp((u-k-.14)/.66))/steps);
        }
    };
    static Walk still(double x) { return {x, x}; }

    struct Fade {
        double from = 0, target = 0, began = 0, takes = .15;
        double at(double now) const { return std::lerp(from, target, ramp((now-began)/takes)); }
        void to(double value, double now, double over = .15) {
            if (value != target) *this = {at(now), value, now, over};
        }
    };

    struct Step { int face = 0; double x = 0, began = 0, ends = 0; };
    struct Bent { int face = 0, way = 0; };

    void settle(int face, const Point& where) {
        home = base = goal = face;
        spot = where;
        walk = still(where.x);
        landing.reset();
        bent.reset();
        step = {};
        upright = fold = hold = {};
        peeking = across = false;
        way = heading = 0;
        furthest = turn.pos;
    }

    bool astray(double now) const { return home == base && std::abs(walk.at(now)-spot.x) > 1 && walk.target != spot.x; }

    // The fingers over the last moments, and the way they are going. One frame says nothing about either.
    void feel(double now) {
        trail.push_back({now, turn.pos});
        while (trail.size() > 2 && trail[1].x <= now-.3) trail.pop_front();
        if (!heading) {
            if (std::abs(turn.pos-furthest) > .012) heading = turn.pos > furthest ? 1 : -1, furthest = turn.pos;
        } else if ((turn.pos-furthest)*heading >= 0) furthest = turn.pos;
        else if ((furthest-turn.pos)*heading > back) heading = -heading, furthest = turn.pos;
    }
    double speed(double over, double now) const {
        double travel = 0, since = now;
        for (size_t i = trail.size(); i-- > 1 && since > now-over;) {
            travel += std::abs(trail[i].y-trail[i-1].y);
            since = trail[i-1].x;
        }
        return now-since > .05 ? travel/(now-since) : 1e9;
    }

    // Lean, look, step round. Everything here is the drag's own doing and runs backward the same way.
    void around(std::vector<std::string>& news, double now) {
        using namespace kickflip::turn;
        if (now < step.ends) return;
        const double left = showing(turn, home), right = showing(turn, home+way);
        const bool on_it = way && heading == way;
        const auto cross = [&] {
            step = {home, walk.target, now, now+.42};
            home += way;
            const double edge = way > 0 ? 0 : turn.w;
            const bool near = home == base && std::abs(spot.x-edge) < 1.5*size;
            walk = still(near ? spot.x : edge+way*inside*size);
            peeking = false;
            across = true;
            hold = {};
            fold.to(0, now, .2);
            news.push_back(std::format("round {} {:.2f} {:.4f} {:.4f}", way, walk.target/unit, step.began, step.ends));
        };
        if (peeking) {
            if (!on_it || right < .02) retreat(news, now, 1e18);
            else if (speed(.12, now) > quick) {
                peeking = false;
                walk = still(walk.at(now));
                upright.to(0, now);
                fold.to(0, now);
                news.push_back(way > 0 ? "lean 1" : "lean -1");
            } else if (now >= walk.ends && (left < last || (left < round && now-walk.ends > enough && speed(.3, now) > .04)))
                cross();
            return;
        }
        if (on_it && right > .04 && now-turned > .2 && speed(.3, now) < slow) {
            if (hold.target > 0 && left < last) return cross(); // swept past his face and slowed down again
            const double from = walk.at(now), to = way > 0 ? turn.w-corner*size : corner*size;
            const int steps = std::abs(to-from) < 2 ? 0 : std::max(1, int(std::ceil(std::abs(to-from)/(stride*size))));
            const double starts = std::max(now, turned+.38), arrives = starts+steps*pace;
            // He has to be there while there is still a corner to look round.
            if (steps > most || (left-last)/(std::max(.01, speed(.3, now))*turn.step) < arrives-now) return;
            walk = {from, to, starts, arrives, steps};
            peeking = true;
            bent = {home, way};
            upright.to(1, now, .25);
            fold.to(1, now, arrives-now+.2);
            hold.to(1, now);
            news.push_back(std::format("peek {} {:.2f} {:.4f} {:.4f} {}", way, (to-from)/unit, starts, arrives, steps));
        } else if (!on_it && astray(now)) retreat(news, now, 1e18);
    }

    // His head comes in, and he goes back to where he stood. At the latest when the cube is home.
    void retreat(std::vector<std::string>& news, double now, double latest) {
        const double from = walk.at(now), to = home == base ? spot.x : from;
        const int steps = std::abs(to-from) < 2 ? 0 : std::max(1, int(std::ceil(std::abs(to-from)/(stride*size))));
        double starts = now+.18, arrives = starts+steps*pace;
        if (arrives > latest) {
            arrives = std::max(now+.08, latest);
            starts = now+std::min(.18, (arrives-now)*.25);
        }
        walk = {from, to, starts, arrives, steps};
        peeking = false;
        upright.to(0, now, .25);
        fold.to(0, now);
        hold.to(0, now);
        news.push_back(std::format("in {:.2f} {:.4f} {:.4f} {}", (to-from)/unit, starts, arrives, steps));
    }

    double rise() const { return size*(move == Move::flip ? .95 : move == Move::hop ? .5 : .2); }
    // How far past the corner he may be drawn. He stands in front of his face, so nothing is cut while the face is
    // toward you; as it goes edge-on the corner closes over him.
    double edgeMargin() const {
        const double left = kickflip::turn::showing(turn, home);
        return left > .35 ? turn.w : size*1.5*std::max(-1., left/.35);
    }
    // From a look on he has a mitten on the corner, so it does not close over him however fast the cube goes.
    double kept(double now) const {
        const double margin = edgeMargin();
        return std::lerp(margin, std::max(margin, size*1.5), hold.at(now));
    }

    STurn turn;
    bool on = false, missed = false, released = false, peeking = false, across = false;
    int first = 0, base = 0, home = 0, goal = 0, way = 0, heading = 0; // home: the face he stands on, base: his own
    Point spot;
    Walk walk;
    Step step;
    Fade upright, fold, hold;
    std::optional<Bent> bent;
    std::deque<Point> trail; // when, and where the fingers had the cube
    std::optional<Point> landing;
    std::optional<double> braced;
    Move move = Move::none;
    double began = 0, lands = 0, known = 0, margin = 0, switched = -quiet, furthest = 0, turned = 0;
};
}

#pragma GCC visibility pop
