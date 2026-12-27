// Little Bro on a turning cube, without a compositor: the same spring and geometry Kickflip uses, stepped at 60 Hz.
#include "../src/world-ride.hpp"

#include <cstdio>
#include <cstdlib>
#include <string>

using bruddy::Ride;
using kickflip::turn::STurn;
using namespace kickflip::turn;

namespace {
int failed = 0;
void check(bool ok, const char* what) {
    if (ok) return;
    std::printf("FAIL %s\n", what);
    ++failed;
}
bool near(double a, double b, double by) { return std::abs(a-b) <= by; }

struct Cube {
    STurn t;
    double now = 1000, k = 0;
    Ride::Point from{1700, 1060};
    Ride ride;
    std::vector<std::string> news;

    explicit Cube(int flags) {
        t.flags = TURNING | flags;
        t.w = 1920, t.h = 1080, t.focal = 1300;
    }
    bool said(const std::string& what) const {
        for (const auto& line : news) if (line.starts_with(what)) return true;
        return false;
    }
    // Kickflip's own frame: the spring, then the pull-back.
    void frame(double dt = 1./60) {
        now += dt;
        if (!t.is(DRAGGING)) {
            double x = t.pos-t.target;
            kickflip::physics::springStep(x, t.vel, {1, t.stiffness, t.damping}, dt);
            t.pos = t.target+x;
        }
        t.visual = t.pos;
        t.pullback = 300*std::min(1., 4*std::abs(t.visual-std::round(t.visual)));
        news = ride.frame(t, from, now);
    }
    bool settled() const { return kickflip::physics::springSettled(t.pos-t.target, t.vel); }
    void over() {
        t.flags = SETTLED;
        news = ride.frame(t, {}, now);
    }
    void drag(double to, int frames) {
        const double from = t.pos;
        for (int i = 1; i <= frames; ++i) {
            t.pos = from+(to-from)*i/frames;
            frame();
            if (i == 1) ride.plant(now);
        }
    }
    // Shuffles and looks the way the worker would; the cube goes `faces` in `seconds`.
    void slowly(double faces, double seconds) {
        const double from = t.pos;
        std::vector<std::string> all;
        for (double at = 1./60; at < seconds+1e-6; at += 1./60) {
            t.pos = from+faces*std::min(1., at/seconds);
            frame();
            if (!planted) ride.plant(now), planted = true;
            all.insert(all.end(), news.begin(), news.end());
        }
        news = all;
    }
    bool planted = false;
    void release(int target, double velocity) {
        t.flags = TURNING;
        t.target = target;
        t.vel = velocity;
        frame(1./240);
    }
};

void projection() {
    STurn t{.flags = TURNING, .w = 1920, .h = 1080, .focal = 1300};
    const auto still = project(t, 0, 300, 900);
    check(near(still.x, 300, 1e-6) && near(still.y, 900, 1e-6) && near(still.scale, 1, 1e-9), "a face at rest is the glass");
    t.visual = .4, t.pullback = 250;
    const auto a = project(t, 0, 1920, 500), b = project(t, 1, 0, 500);
    check(near(a.x, b.x, 1e-6) && near(a.y, b.y, 1e-6), "two faces share their corner");
    t.visual = 0;
    for (; showing(t, 0) > 0; t.visual += .001) {}
    check(near(project(t, 0, 100, 540).x, project(t, 0, 1920, 540).x, 4), "an edge-on face is one line");
}

void slowDragAndBack() {
    Cube c(DRAGGING);
    c.drag(.3, 60);
    const auto out = c.ride.look(c.now);
    check(out.lean > .1 && out.lean < Ride::leanMost, "he leans toward the face coming round");
    check(near(out.shoes.scale, project(c.t, 0, 1700, 1060).scale, 1e-6) && near(out.shoes.x, project(c.t, 0, 1700, 1060).x, 1e-6),
          "his shoes stay on the face, under the fingers");
    const auto held = c.ride.look(c.now+3);
    check(near(held.lean, out.lean, 1e-9) && near(held.shoes.x, out.shoes.x, 1e-9), "fingers still: he is still");
    c.drag(.15, 30);
    const double less = c.ride.look(c.now).lean;
    c.drag(.3, 30);
    check(less < out.lean && near(c.ride.look(c.now).lean, out.lean, 1e-9), "the lean follows the angle both ways");
    c.release(0, 0);
    check(c.said("back") && !c.ride.moving(), "taken back: no launch");
    while (!c.settled()) c.frame();
    check(near(c.ride.look(c.now).lean, 0, .001) && near(c.ride.look(c.now).shoes.x, 1700, 1), "home again, upright");
    c.over();
    check(c.said("over settled") && !c.ride.active(), "the turn ends");
    // Going back the other way leans the other way.
    Cube d(DRAGGING);
    d.drag(-.3, 60);
    check(d.said("side") == false && d.ride.look(d.now).lean < -.1, "the other corner, the other lean");
}

void flick() {
    Cube c(DRAGGING);
    c.drag(.3, 12);
    c.release(1, 5);
    check(c.said("go flip 1"), "one quick face: the whole trick");
    const double lands = c.ride.ends();
    check(!c.ride.land({200, 1060}, lands-.05), "a spot that comes too late is refused");
    double highest = 1e9, last = c.ride.look(c.now).shoes.x;
    bool smooth = true;
    for (int i = 0; !c.settled(); ++i) {
        c.frame();
        if (i == 2) check(c.ride.land({1500, 1000}, c.now), "a clear spot on the new face");
        const auto out = c.ride.look(c.now);
        highest = std::min(highest, out.shoes.y);
        smooth &= std::abs(out.shoes.x-last) < 320;
        last = out.shoes.x;
        if (i > 8 && !c.settled()) check(out.visible && !out.side, "in the air he is whole");
    }
    const auto down = c.ride.look(c.now);
    check(near(c.now, lands, .02), "the landing was predicted to the frame");
    check(near(down.shoes.x, 1500, 1.5) && near(down.shoes.y, 1000, 1.5) && near(down.shoes.scale, 1, .002),
          "wheels down on the first settled frame, on the spot");
    check(highest < 1000-40 && smooth, "he pops over the corner without a jump cut");
    c.over();
    // Straight after, he only steps.
    Cube again(DRAGGING);
    again.ride = c.ride;
    again.now = c.now+5;
    again.drag(.3, 12);
    again.release(1, 5);
    check(again.said("go step"), "a busy stretch: he steps");
}

// Between the frames of one turn he never jumps, whatever the fingers do.
struct Path {
    Cube& c;
    double x = c.ride.look(c.now).shoes.x, most = 0;
    void see() {
        const double next = c.ride.look(c.now).shoes.x;
        most = std::max(most, std::abs(next-x));
        x = next;
    }
};

void peek() {
    for (const int way : {1, -1}) {
        const auto mirror = [&](double x) { return way > 0 ? x : 1920-x; };
        Cube c(DRAGGING);
        c.ride.size = 108, c.ride.unit = 1.5;
        c.from = {mirror(1812), 1060};
        c.slowly(.2*way, .7);
        check(!c.said("peek"), "nothing to see yet: he only leans");
        c.slowly(.18*way, .6);
        check(c.said("peek "+std::to_string(way)), "slow enough: over to the corner");
        c.slowly(0, 1.5);
        const auto held = c.ride.look(c.now);
        const auto edge = project(c.t, 0, mirror(1920), 1060);
        check(near(held.shoes.x, project(c.t, 0, mirror(1920-108*Ride::corner), 1060).x, 1), "he stands by it");
        check(near(held.lean, 0, 1e-6) && near(held.fold, 1, 1e-6) && near(held.crease, edge.x, 1e-6), "and goes round it, not over it");
        const auto near_side = c.ride.drape({edge.x-way*20, 900}, held), far_side = c.ride.drape({edge.x+way*40, 900}, held);
        check(near(near_side.x, edge.x-way*20, 1e-9) && (far_side.x-edge.x)*way > 2 && (far_side.x-edge.x)*way < 39,
              "what is past the edge lies on the next face");
        check(c.news.empty(), "held still: nothing more to say");

        // Taken back: head in, and home on foot before the cube is.
        c.slowly(-.05*way, .2);
        Path path{c};
        check(c.said("in "), "taken back: his head comes in");
        for (int i = 0; i < 40; ++i) c.slowly(-.005*way, 1./60), path.see();
        check(!c.said("peek"), "and stays in");
        c.release(0, 0);
        while (!c.settled()) c.frame(), path.see();
        check(near(c.ride.look(c.now).shoes.x, mirror(1812), 1.5) && path.most < 40, "back where he stood, without a jump");
    }

    // An unsteady hand is not a change of mind, and one quick frame is not a flick.
    Cube shaky(DRAGGING);
    shaky.from = {1860, 1060};
    shaky.slowly(.36, 1.2);
    int changes = 0;
    for (int i = 0; i < 60; ++i) {
        shaky.slowly(i%2 ? .012 : -.012, 1./60);
        for (const auto& line : shaky.news) changes += line.starts_with("in") || line.starts_with("peek") || line.starts_with("lean");
        shaky.slowly(0, 4./60);
    }
    check(changes == 0, "a shaky hold does not flicker");

    // Too far to walk there: he leans and looks from where he is.
    Cube far(DRAGGING);
    far.from = {300, 1060};
    far.slowly(.4, 1.6);
    check(!far.said("peek") && far.ride.look(far.now).lean > .1, "too far from the corner: only the lean");
    Cube calm(DRAGGING);
    calm.ride.calm = true;
    calm.from = {1860, 1060};
    calm.slowly(.4, 1.6);
    check(!calm.said("peek"), "reduced motion: no peek");

    // A peek that turns into a flick.
    Cube quick(DRAGGING);
    quick.from = {1860, 1060};
    quick.slowly(.38, 1.4);
    check(quick.said("peek"), "a peek first");
    quick.slowly(0, .8);
    quick.slowly(.2, .1);
    check(quick.said("lean 1"), "speeding up: the lean again");
    Path path{quick};
    quick.release(1, 5);
    check(quick.said("go flip 1") && quick.ride.page() == 1, "and the whole trick from the corner");
    path.see();
    quick.ride.land({1500, 1000}, quick.now);
    check(path.most < 200, "no jump into it");
    while (!quick.settled()) quick.frame();
    check(near(quick.ride.look(quick.now).shoes.x, 1500, 1.5), "down on the spot");

    // The same from half way round: the cube is past his face before the fingers are up. He holds on to the corner.
    for (const int way : {1, -1}) {
        Cube flick(DRAGGING);
        flick.from = {way > 0 ? 1860. : 60., 1060};
        flick.slowly(.5*way, 1.4);
        flick.slowly(0, .5);
        check(flick.said("peek") || flick.ride.look(flick.now).fold > .99, "a peek from half way");
        const auto seen = [&] {
            const auto out = flick.ride.look(flick.now);
            return out.visible && (!out.side || (out.edge-out.shoes.x)*way > 1.2*flick.ride.size);
        };
        const auto side = [&] { return flick.ride.look(flick.now).shoes.x-project(flick.t, way, way > 0 ? 0 : 1920, 1060).x; };
        bool there = true;
        for (int i = 0; i < 7; ++i) flick.slowly(.06*way, 1./60), there &= seen();
        check(showing(flick.t, 0) < 0 && std::abs(side()) < 1, "his face is gone and he is at the corner");
        flick.release(way, 4*way);
        check(flick.said("go flip"), "the whole trick, off the corner");
        flick.ride.land({960, 1060}, flick.now);
        while (!flick.settled()) flick.frame(), there &= seen();
        check(there, "in sight all the way");
        check(near(flick.ride.look(flick.now).shoes.x, 960, 1.5), "and down");
    }
    // Swept past his face and held there: he steps round. No room on that page: the corner closes over him after all.
    Cube swept(DRAGGING);
    swept.from = {1860, 1060};
    swept.slowly(.5, 1.4);
    swept.slowly(.4, .15);
    swept.slowly(0, .5);
    check(swept.said("round 1"), "slow again on the far side: he steps round");
    Cube full(DRAGGING);
    full.from = {1860, 1060};
    full.slowly(.5, 1.4);
    full.slowly(.4, .15);
    full.release(1, 3);
    full.ride.stay(full.now);
    for (int i = 0; i < 12; ++i) full.frame();
    check(!full.ride.look(full.now).visible, "no spot for him: gone with the old page");
}

void stepRound() {
    Cube c(DRAGGING);
    c.from = {1860, 1060};
    c.slowly(.4, 1.6);
    Path path{c};
    std::string round;
    for (int i = 0; i < 90 && round.empty(); ++i) {
        c.slowly(.005, 1./60), path.see();
        for (const auto& line : c.news) if (line.starts_with("round")) round = line;
    }
    check(!round.empty() && c.ride.home_page() == 1, "still slow: he follows the corner and steps round it");
    for (int i = 0; i < 60; ++i) c.slowly(.004, 1./60), path.see();
    const auto there = c.ride.look(c.now);
    check(near(there.shoes.x, project(c.t, 1, 72*Ride::inside, 1060).x, 1) && near(there.lean, 0, 1e-6) && !there.side,
          "upright on the next page, by its corner");
    check(path.most < 60, "in one stride");
    check(!c.said("side") && !c.said("peek"), "looking ahead, not back");
    c.release(1, 0);
    check(!c.said("go") && !c.said("back"), "that is the page he is on already");
    while (!c.settled()) c.frame();
    check(near(c.ride.look(c.now).shoes.x, 72*Ride::inside, 1), "and he is standing on it when it stops");
    c.over();
    check(c.said("over settled"), "the turn ends");

    // Changed his mind on the far side: one step home.
    Cube d(DRAGGING);
    d.from = {1860, 1060};
    d.slowly(.4, 1.6);
    d.slowly(.35, 1.6);
    check(d.ride.home_page() == 1, "round the corner");
    d.release(0, 0);
    check(d.said("go step -1") && d.ride.page() == 0, "taken back from there: a step to his own page");
    check(d.ride.land({1860, 1060}, d.now), "to his own spot");
    while (!d.settled()) d.frame();
    check(near(d.ride.look(d.now).shoes.x, 1860, 1.5), "where he stood");
}

void otherTurns() {
    Cube key(KEYBOARD);
    key.t.target = 1;
    key.frame(0);
    check(key.said("begin") && key.said("go hop"), "a keyboard switch: a hop");
    Cube calm(KEYBOARD);
    calm.ride.calm = true;
    calm.t.target = -1;
    calm.frame(0);
    check(calm.said("go step -1"), "reduced motion: a step across");
    calm.ride.plant(calm.now);
    for (int i = 0; i < 6; ++i) calm.frame();
    check(calm.ride.look(calm.now).lean == 0, "reduced motion: no lean");
    Cube far(KEYBOARD);
    far.t.target = 3;
    far.frame(0);
    check(far.said("away") && !far.ride.moving(), "several faces: he goes with his own");
    for (int i = 0; i < 20; ++i) far.frame();
    check(!far.ride.look(far.now).visible, "and out of sight with it");
    // No spot at all: he pops, comes down on the old face and leaves with it.
    Cube lost(DRAGGING);
    lost.drag(.2, 12);
    lost.release(1, 4);
    while (!lost.settled()) lost.frame();
    check(!lost.ride.look(lost.now).visible, "no clear spot: he does not appear on the page");
    // Flicked on while he is in the air.
    Cube twice(DRAGGING);
    twice.drag(.3, 12);
    twice.release(1, 5);
    twice.ride.land({1500, 1000}, twice.now);
    for (int i = 0; i < 5; ++i) twice.frame();
    twice.t.target = 2;
    twice.frame();
    check(twice.said("away"), "a second face under way: he stays with the first");
}

void lostDisplay() {
    Cube cube(DRAGGING);
    cube.drag(.3, 6);
    check(cube.ride.active(), "he began riding before unplug");
    auto last = cube.t;
    last.flags = 0;
    using Value = std::variant<const int*, int, double>;
    const auto event = pack<Value>(static_cast<const int*>(nullptr), last);
    STurn end;
    check(unpack(event, end), "the last geometry survives unplug");
    cube.news = cube.ride.frame(end, {}, cube.now);
    check(cube.said("over aborted") && !cube.ride.active(), "a lost display lets him go");
    check(cube.ride.frame(end, {}, cube.now).empty(), "he only leaves once");
    cube.frame();
    check(cube.said("begin"), "he can take the next turn");
}

void twoDisplays() {
    const int laptop = 0, dock = 0;
    bruddy::Elsewhere<const int*> turns; // he is on the laptop's display
    check(!turns.joins(&dock, true, false), "the other display turns: none of his business");
    check(turns.joins(&laptop, true, true), "his own begins while that goes on: he goes along from the start");
    check(!turns.joins(&dock, false, false) && turns.joins(&laptop, true, true), "the other one is done first: he goes on");
    turns.joins(&laptop, false, true);
    turns.joins(&dock, true, false);
    check(!turns.joins(&dock, true, true), "he comes to a display in the middle of its turn: not this time");
    turns.joins(&laptop, true, false);
    turns.joins(&laptop, false, false);
    check(!turns.joins(&dock, true, true), "another display is done: that turn is still not his");
    turns.joins(&dock, false, true);
    check(turns.joins(&dock, true, true), "the next one there is");
}
}

int main() {
    projection();
    slowDragAndBack();
    flick();
    peek();
    stepRound();
    otherTurns();
    twoDisplays();
    lostDisplay();
    if (!failed) std::puts("ride: OK");
    return failed ? EXIT_FAILURE : EXIT_SUCCESS;
}
