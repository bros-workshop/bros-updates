// Movement for the pretend hand. Everything the camera would see of a person at a desk, as far as it matters here.
#include "pretend.hpp"

#include <random>

namespace pretend {
    namespace {
        struct Dice {
            std::mt19937 r;
            double       in(double a, double b) { return std::uniform_real_distribution<>(a, b)(r); }
            double       bell(double s) { return std::normal_distribution<>(0, s)(r); }
        };

        // Poses between key moments, eased like a hand moves (slow, fast, slow), with a little tremor.
        class Film {
          public:
            explicit Film(Dice& d) : m_d(d) {}
            Film& key(double after, const Pose& p) {
                m_t += after;
                m_keys.push_back({m_t, p});
                return *this;
            }
            Film& hold(double time) { return key(time, m_keys.back().second); }
            std::vector<Pose> make() {
                std::vector<Pose> out;
                double            sx = 0, sy = 0, sr = 0;
                for (double t = 0; t <= m_t; t += 1 / 60.0) {
                    size_t k = 0;
                    while (k + 1 < m_keys.size() && m_keys[k + 1].first <= t)
                        ++k;
                    const auto&  a = m_keys[k];
                    const auto&  b = m_keys[std::min(k + 1, m_keys.size() - 1)];
                    double       u = b.first > a.first ? (t - a.first) / (b.first - a.first) : 1;
                    u              = u * u * u * (10 - 15 * u + 6 * u * u);
                    const auto   m = [&](double Pose::*f) { return a.second.*f + (b.second.*f - a.second.*f) * u; };
                    Pose         p = a.second;
                    for (double Pose::*f : {&Pose::x, &Pose::y, &Pose::z, &Pose::yaw, &Pose::pitch, &Pose::roll, &Pose::spread, &Pose::pinch, &Pose::fist})
                        p.*f = m(f);
                    for (int i = 0; i < 4; ++i)
                        p.curl[i] = a.second.curl[i] + (b.second.curl[i] - a.second.curl[i]) * u;
                    p.shown = a.second.shown && b.second.shown;
                    sx += -0.12 * sx + m_d.bell(0.00025);
                    sy += -0.12 * sy + m_d.bell(0.00025);
                    sr += -0.12 * sr + m_d.bell(0.10);
                    p.x += sx;
                    p.y += sy;
                    p.roll += sr;
                    out.push_back(p);
                }
                return out;
            }
            double seconds() const { return m_t; }

          private:
            Dice&                                m_d;
            double                               m_t = 0;
            std::vector<std::pair<double, Pose>> m_keys;
        };

        Pose person(Dice& d) {
            Pose p;
            p.left = d.in(0, 1) < 0.4;
            p.size = d.in(0.082, 0.107);
            p.z    = -d.in(0.42, 0.75);
            p.x    = (p.left ? -1 : 1) * d.in(0.04, 0.15);
            p.y    = d.in(-0.06, 0.06);
            p.yaw  = d.bell(9);
            p.pitch = d.bell(8);
            p.roll  = d.bell(9);
            for (double& c : p.curl)
                c = std::max(0.0, 8 + d.bell(5));
            p.spread = d.in(0.7, 1.2);
            return p;
        }
        Pose down(Pose p) { // out of the picture, below
            p.y -= 0.42;
            p.pitch -= 35;
            return p;
        }
        Pose pinched(Pose p, Dice& d) {
            p.pinch = 1;
            for (int i = 1; i < 4; ++i)
                p.curl[i] = 14 + d.in(0, 30);
            return p;
        }
        Pose moved(Pose p, double right, Dice& d, double swing = 0.9) { // the camera faces the person: their right is the picture's left
            p.x -= right;
            p.y += d.bell(0.012) - 0.25 * std::fabs(right) * d.in(-0.2, 0.6);
            p.z += d.bell(0.012);
            p.roll += right * 100 * d.in(0.2, swing); // an arm swings around its elbow
            p.yaw += right * 100 * d.in(-0.6, 0.6);
            return p;
        }
        // Somebody about to swipe `far` to their right: the hand is on its own side, and the way it goes crosses the middle of that.
        Pose swiper(Dice& d, double far) {
            Pose p = person(d);
            p.x    = (p.left ? 1 : -1) * d.in(0, 0.12) + far * d.in(0.35, 0.65);
            p.yaw += d.bell(14);
            p.pitch += d.bell(6);
            for (double& c : p.curl)
                c += d.in(0, 16);
            return p;
        }
    }

    std::vector<Clip> deliberate(unsigned seed) {
        Dice              d{std::mt19937(seed * 69069u + 5)};
        std::vector<Clip> out;
        const auto        add = [&](const char* name, Film& f, std::vector<int> turns) { out.push_back({name, f.seconds(), f.make(), std::move(turns)}); };
        for (int way : {1, -1}) {
            const double far = way * d.in(0.15, 0.30), pace = d.in(0.35, 0.95); // meters, and meters a second on average
            const Pose   from = swiper(d, far), to = moved(from, far, d, 1.5);
            const double time = std::fabs(far) / pace, reach = d.in(0.35, 0.8), wait = d.in(0, 1) < 0.35 ? 0 : d.in(0.05, 0.6);
            const auto   start = [&](Film& f) { f.key(0, down(from)).key(reach, from).hold(wait).key(time, to); };
            {
                Film f(d);
                start(f);
                f.hold(d.in(0, 0.35)).key(0.45, down(to));
                add(way > 0 ? "right" : "left", f, {way});
            }
            { // and once more the same way: in between the hand comes back, looser and slower
                Film f(d);
                Pose back = moved(to, -far + d.bell(0.03), d, 1.5), again = moved(back, far * d.in(0.85, 1.15), d, 1.5);
                for (double& c : back.curl)
                    c += d.in(0, 25);
                start(f);
                f.hold(d.in(0, 1) < 0.4 ? 0 : d.in(0.05, 0.5)).key(std::fabs(far) / d.in(0.25, 0.7), back).hold(d.in(0, 1) < 0.5 ? 0 : d.in(0, 0.4)).key(time, again).hold(d.in(0, 0.3)).key(0.45, down(again));
                add("twice", f, {way, way});
            }
            { // looks at where that went, then swipes back from there
                Film f(d);
                start(f);
                f.hold(d.in(0.9, 1.8)).key(time, from).hold(d.in(0, 0.3)).key(0.45, down(from));
                add("and undo", f, {way, -way});
            }
        }
        return out;
    }

    std::vector<Clip> undone(unsigned seed) {
        Dice              d{std::mt19937(seed * 40503u + 11)};
        std::vector<Clip> out;
        const auto        add = [&](const char* name, Film& f) { out.push_back({name, f.seconds(), f.make(), {}}); };
        const double      way = d.in(0, 1) < 0.5 ? 1 : -1, reach = d.in(0.35, 0.8), wait = d.in(0, 0.5);
        const auto        start = [&](Film& f, const Pose& from) { f.key(0, down(from)).key(reach, from).hold(wait); };
        { // stops short
            const double far  = way * d.in(0.03, 0.13);
            const Pose   from = swiper(d, far), to = moved(from, far, d, 1.5);
            Film         f(d);
            start(f, from);
            f.key(d.in(0.15, 0.4), to).hold(d.in(0.3, 0.8)).key(0.4, down(to));
            add("short", f);
        }
        { // comes back before it is over
            const double far  = way * d.in(0.08, 0.13); // past 14 cm it counts
            const Pose   from = swiper(d, far), to = moved(from, far, d, 1.5);
            Film         f(d);
            start(f, from);
            f.key(d.in(0.18, 0.4), to).key(d.in(0.25, 0.6), from).hold(0.2).key(0.4, down(from));
            add("and back", f);
        }
        { // drops out of the picture on the way
            const double far  = way * d.in(0.08, 0.13); // past 14 cm it counts
            const Pose   from = swiper(d, far), to = moved(from, far, d, 1.5);
            Film         f(d);
            start(f, from);
            f.key(d.in(0.18, 0.4), to).key(0.25, down(to)).hold(0.4);
            add("lost", f);
        }
        return out;
    }

    std::vector<Clip> tricky(unsigned seed) {
        Dice              d{std::mt19937(seed * 2246822519u + 3)};
        std::vector<Clip> out;
        const auto        add = [&](const char* name, Film& f) { out.push_back({name, f.seconds(), f.make(), {}}); };
        const double      way = d.in(0, 1) < 0.5 ? 1 : -1;
        { // a big hello from the elbow
            const Pose   open = swiper(d, 0);
            const double wide = d.in(0.09, 0.16), beat = d.in(0.2, 0.38);
            Film         f(d);
            f.key(0, down(open)).key(0.5, open).hold(d.in(0, 0.3));
            for (int i = 0; i < 6; ++i) {
                Pose p = open;
                p.x += (i % 2 ? -1 : 1) * way * wide * d.in(0.85, 1.15);
                p.roll += (i % 2 ? 1 : -1) * way * wide * 150;
                f.key(beat, p);
            }
            f.key(0.4, down(open));
            add("big wave", f);
        }
        { // reaches across the desk for something, palm down
            Pose from = swiper(d, way * 0.25);
            from.pitch -= d.in(40, 75);
            from.y -= d.in(0.02, 0.10);
            Pose to = moved(from, way * d.in(0.18, 0.35), d);
            to.z += d.in(-0.05, 0.08);
            Film f(d);
            f.key(0, down(from)).key(d.in(0.3, 0.6), from).key(d.in(0.35, 0.8), to).hold(d.in(0.2, 0.6)).key(d.in(0.35, 0.8), from).key(0.4, down(from));
            add("reach", f);
        }
        { // brushes hair or an insect away: up to the head and off to the side
            Pose from = swiper(d, way * 0.12);
            from.yaw += (from.left ? -1 : 1) * d.in(25, 70);
            Pose to = moved(from, way * d.in(0.10, 0.22), d);
            to.y += d.in(-0.10, 0.12);
            to.yaw += d.bell(25);
            Film f(d);
            f.key(0, down(from)).key(d.in(0.3, 0.6), from).key(d.in(0.2, 0.5), to).key(0.4, down(to));
            add("brush", f);
        }
        { // points along something on the screen
            Pose from = swiper(d, way * 0.2);
            for (int i = 1; i < 4; ++i)
                from.curl[i] = d.in(60, 90);
            const Pose to = moved(from, way * d.in(0.12, 0.30), d);
            Film       f(d);
            f.key(0, down(from)).key(0.5, from).hold(d.in(0, 0.3)).key(d.in(0.4, 1.2), to).hold(0.2).key(0.4, down(to));
            add("point", f);
        }
        { // comes in from the side, open, and settles
            const Pose rest = swiper(d, 0);
            Pose       side = rest;
            side.x += way * 0.45;
            Film f(d);
            f.key(0, side).key(d.in(0.4, 0.9), rest).hold(d.in(0.2, 1.5)).key(0.4, down(rest));
            add("side", f);
        }
        { // tells a story with both arms: wide, quick, and often with an open hand
            const Pose p = swiper(d, 0);
            Film       f(d);
            f.key(0, down(p));
            for (double t = 0; t < 20;) {
                Pose q = p;
                q.x += d.bell(0.10);
                q.y += d.bell(0.07);
                q.z += d.bell(0.05);
                q.yaw += (p.left ? -1 : 1) * 15 + d.bell(35);
                q.pitch += d.bell(22);
                q.roll += d.bell(22);
                const double bent = std::max(0.0, d.in(-40, 60));
                for (double& c : q.curl)
                    c = std::max(0.0, bent + d.bell(10));
                q.spread        = d.in(0.3, 1.2);
                const double go = d.in(0.22, 0.7);
                f.key(go, q);
                t += go;
                if (d.in(0, 1) < 0.3) {
                    const double wait = d.in(0.1, 0.7);
                    f.hold(wait);
                    t += wait;
                }
            }
            f.key(0.4, down(p));
            add("story", f);
        }
        return out;
    }

    std::vector<Clip> everyday(unsigned seed) {
        Dice              d{std::mt19937(seed * 2654435761u + 7)};
        std::vector<Clip> out;
        const auto        add = [&](const char* name, Film& f) { out.push_back({name, f.seconds(), f.make(), {}}); };
        { // a wave, sometimes with a moment of stillness first
            const Pose   open = person(d);
            Film         f(d);
            const double wide = d.in(0.04, 0.11), beat = d.in(0.14, 0.3);
            f.key(0, down(open)).key(0.5, open).hold(d.in(0, 0.5));
            for (int i = 0; i < 6; ++i) {
                Pose p = open;
                p.x += (i % 2 ? -1 : 1) * wide;
                p.roll += (i % 2 ? 1 : -1) * wide * 200;
                f.key(beat, p);
            }
            f.key(0.4, down(open));
            add("wave", f);
        }
        { // reach for a mug, drink, put it back
            Pose p = person(d);
            p.yaw  = (p.left ? -1 : 1) * d.in(55, 85);
            Pose reach = p, grip = p, drink;
            reach.y -= 0.16;
            reach.z += 0.10;
            grip = reach;
            for (double& c : grip.curl)
                c = d.in(35, 50);
            grip.pinch = d.in(0.1, 0.5);
            drink      = grip;
            drink.x *= 0.3;
            drink.y = 0.0;
            drink.pitch += 20;
            Film f(d);
            f.key(0, down(p)).key(0.6, reach).key(0.3, grip).key(0.8, drink).hold(d.in(0.6, 1.5)).key(0.8, grip).key(0.2, reach).key(0.5, down(p));
            add("mug", f);
        }
        { // nose, glasses, hair: fingers together near the face
            Pose p = person(d);
            p.yaw += (p.left ? -1 : 1) * d.in(20, 70);
            p.x *= 0.4;
            Pose q = pinched(p, d);
            q.y += 0.03;
            Pose r = q;
            r.x += d.in(-0.02, 0.02);
            r.y += 0.02;
            Film f(d);
            f.key(0, down(p)).key(0.5, q);
            for (int i = 0; i < 4; ++i)
                f.key(d.in(0.1, 0.3), i % 2 ? q : r);
            f.key(0.5, down(p));
            add("face", f);
        }
        { // resting a chin, or a hand on the desk in view: still and closed, or still and seen from the side
            Pose p = person(d);
            for (double& c : p.curl)
                c = d.in(50, 90);
            p.fist = d.in(0.5, 1);
            Film f(d);
            f.key(0, down(p)).key(0.6, p).hold(3).key(0.5, down(p));
            add("rest", f);
        }
        { // putting a hand up as if to say "wait", and taking it down again: a show, but no turn
            const Pose p = person(d);
            Film       f(d);
            f.key(0, down(p)).key(0.4, p).hold(d.in(0.5, 2)).key(0.4, down(p));
            add("wait", f);
        }
        { // picks up a pen or a phone and moves it across: fingers together, but never shown open first
            Pose p = pinched(person(d), d);
            p.pitch -= 25;
            Film f(d);
            f.key(0, down(p)).key(0.5, p).key(0.5, moved(p, d.in(-0.15, 0.15), d)).key(0.4, moved(p, d.in(-0.15, 0.15), d)).key(0.5, down(p));
            add("pen", f);
        }
        { // talking with the hands for twenty seconds, now and then with the fingertips together
            Pose p = person(d);
            Film f(d);
            f.key(0, down(p));
            for (double t = 0; t < 20;) {
                Pose q = p;
                q.x += d.bell(0.06);
                q.y += d.bell(0.05);
                q.z += d.bell(0.04);
                q.yaw += (p.left ? -1 : 1) * 30 + d.bell(35);
                q.pitch += d.bell(20);
                q.roll += d.bell(22);
                const double bent = std::max(0.0, d.in(-20, 70));
                for (double& c : q.curl)
                    c = std::max(0.0, bent + d.bell(10));
                q.pinch         = d.in(0, 1) < 0.2 ? 1 : d.in(0, 0.6);
                q.spread        = d.in(0.3, 1.2);
                const double go = d.in(0.18, 0.7);
                f.key(go, q);
                t += go;
                if (d.in(0, 1) < 0.3) {
                    const double wait = d.in(0.1, 0.7);
                    f.hold(wait);
                    t += wait;
                }
            }
            f.key(0.4, down(p));
            add("talk", f);
        }
        return out;
    }
}
