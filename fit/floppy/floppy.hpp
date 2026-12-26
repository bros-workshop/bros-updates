// The floppy pointer: an ordinary mouse arrow that has lost its stiffness.
//
// Two parts, no dependencies, no clock and no allocation while it runs, so the compositor and Studio's
// preview move and draw the same thing from the same numbers:
//
//   Arrow  the motion. The end of the arrow's tail is held at a fixed distance from the pointer and the
//          rest is a chain of eight links standing on it, with weight, springs in the joints and air to
//          push through. "Tone" is how much stiffness there is right now: none when the pointer was left
//          alone, some while it moves, all of it over something clickable or while a button is down.
//          With full tone the chain settles exactly straight, so the tip is exactly the click point.
//          On top of that the drooping part jiggles as one weight on one spring, and only the hand can start it.
//   draw   the picture. It bends the pointer theme's own arrow (any look, any animation frame) along the
//          chain. The barbs belong to the head and turn with it, so it stays an arrow in every pose.
//          BrOS's open hand bends too: the wrist is held, the palm tilts, and each finger hangs from its own knuckle.
//
// The click point is the real pointer position at all times. Nothing here can move it.
// settled() is true once nothing changes any more: then no frame is needed until the next event.
//
// Halfpipe builds a copy of this file (compositor/src/pointer/cursor/Floppy.hpp). Change it here, test it here,
// and copy it there.
#pragma once

#include <algorithm>
#include <array>
#include <charconv>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <optional>
#include <string_view>

namespace floppy {

struct V2 {
    double x = 0, y = 0;
    V2 operator+(V2 o) const { return {x + o.x, y + o.y}; }
    V2 operator-(V2 o) const { return {x - o.x, y - o.y}; }
    V2 operator*(double k) const { return {x * k, y * k}; }
    double dot(V2 o) const { return x * o.x + y * o.y; }
    double len() const { return std::hypot(x, y); }
};

// Direction of something leaning `a` radians clockwise from straight up, and its derivative.
inline V2 along(double a) { return {std::sin(a), -std::cos(a)}; }
inline V2 across(double a) { return {std::cos(a), std::sin(a)}; }
inline double mix(double a, double b, double t) { return a + (b - a) * t; }

// The four things a person can choose, each 0 to 10. Written "D2 J4 B2 S7".
struct Mix {
    double droop = 2, jiggle = 4, bounces = 2, softness = 7;
    bool   operator==(const Mix&) const = default;

    // Letters in any order, spaces and decimals allowed. A letter that is left out keeps its usual value.
    static std::optional<Mix> parse(std::string_view s) {
        Mix  m;
        bool any = false;
        while (true) {
            const auto at = s.find_first_not_of(" \t,");
            if (at == s.npos)
                return any ? std::optional{m} : std::nullopt;
            double* to = nullptr;
            switch (s[at] | 0x20) {
                case 'd': to = &m.droop; break;
                case 'j': to = &m.jiggle; break;
                case 'b': to = &m.bounces; break;
                case 's': to = &m.softness; break;
                default: return std::nullopt;
            }
            const auto [end, err] = std::from_chars(s.data() + at + 1, s.data() + s.size(), *to);
            if (err != std::errc{} || !std::isfinite(*to))
                return std::nullopt;
            *to = std::clamp(*to, 0.0, 10.0);
            s.remove_prefix(end - s.data());
            any = true;
        }
    }
};

// Lengths below are in arrow lengths (tail end to tip = 1), so every pointer size moves the same way.
constexpr int LINKS = 8;
using Links = std::array<double, LINKS>;
constexpr double TAIL = 0.34;                                       // where the tail meets the head
constexpr std::array<double, LINKS + 1> NODE = {0, .085, .17, .255, TAIL, .55, .73, .88, 1};
constexpr Links MASS = {.05, .05, .05, .07, .26, .24, .17, .11};
// How easily each joint gives, and how far, in radians. The tail is a noodle, the wide part of the head hardly bends, its point does.
constexpr Links GIVE = {.40, .62, .70, .70, .60, .62, .95, 1.15};
constexpr Links LIMIT = {.38, .42, .42, .42, .36, .28, .38, .42};
// How much of the jiggle each link takes: an arrow that is soft nowhere but the tail, the usual one, and one that is soft all over.
constexpr Links ALONG_STIFF = {0, .08, .40, .85, 1, 1, 1, 1};
constexpr Links ALONG = {.08, .26, .50, .76, .94, 1.04, 1.13, 1.18};
constexpr Links ALONG_SOFT = {.08, .22, .40, .60, .86, 1.14, 1.42, 1.62};

struct Feel {
    double floppy    = 1.0;     // more than 1 hangs lower than its springs would let it
    double gravity   = 46;      // arrow lengths / s^2
    double air       = 2.3;     // 1/s
    double inertia   = .80;     // how much of the pointer's own acceleration the arrow feels
    double firm      = 440;     // stiffness at full tone and with none
    double loose     = 5.5;
    double firmDamp  = 1.9;
    double looseDamp = .48;
    double moveTone  = .37;     // tone while it is being moved
    double restDelay = .45;     // s without movement before it starts to give up
    double wake      = .10;     // s to find some tone again when moved
    double perk      = .045;    // s to stiffen over something clickable
    double sag       = .19;     // s to lose it again on the way out
    double wilt      = .95;     // s to lose the rest when left alone
    double jiggle    = 0;       // how much the hand's jerks shake the drooping part
    double hz        = 4.4;     // and how fast and how long that swings
    double zeta      = .15;
    Links  give = GIVE, limit = LIMIT, along = ALONG;

    static Feel of(const Mix& m) {
        Feel         f;
        const double less = std::max(0.0, 7 - m.droop), more = std::max(0.0, m.droop - 7);
        const double quick = std::max(0.0, 5 - m.bounces), slow = std::max(0.0, m.bounces - 5), s = m.softness - 5;
        const double stiffer = std::pow(2, less * .46);
        f.floppy    = 1 + .3 * more;
        f.loose     = 5.5 * stiffer;
        f.looseDamp = .48 * std::sqrt(stiffer) * (1 + .35 * quick) * (1 - .07 * slow);
        f.restDelay = .45 - .07 * quick;
        f.wilt      = .95 * std::pow(.62, quick);
        for (int i = 0; i < LINKS; i++) {
            const bool head = i >= 4;
            f.give[i]  = GIVE[i] * (head ? std::pow(2, s * .5) : i < 3 && s < 0 ? std::pow(2, s * .22) : 1);
            f.limit[i] = LIMIT[i] * (head ? (s < 0 ? 1 + .15 * s : 1 + .05 * s) : s < 0 ? 1 - .06 * s : 1) * (1 + .06 * more);
            f.along[i] = s < 0 ? mix(ALONG[i], ALONG_STIFF[i], -s / 5) : mix(ALONG[i], ALONG_SOFT[i], s / 5);
        }
        f.jiggle = m.jiggle;
        f.hz     = 5.2 - .16 * m.softness;
        f.zeta   = .477 / (.7 + .25 * m.bounces + .05 * m.bounces * m.bounces);     // how many full swings until a twentieth is left
        return f;
    }
};

class Arrow {
  public:
    Feel   feel;
    double lean = -0.5585;      // the arrow's own angle: 32 degrees to the left of straight up; mirrored when goofy

    explicit Arrow(double lean_ = -0.5585, const Mix& mix = {}) : feel(Feel::of(mix)), lean(lean_) { reset(); }

    // Takes a new mix without a jump: the arrow swings to where the new one hangs.
    void set(const Mix& mix) {
        feel      = Feel::of(mix);
        m_settled = false;
    }

    // Standing straight, as the ordinary pointer does.
    void reset() {
        m_a.fill(lean);
        m_w.fill(0);
        m_tone = 1;
        m_v = m_vFast = {};
        m_quiet = m_bob = m_bobV = 0;
        m_settled = false;
    }

    // One step of `dt` seconds. `moved`: how far the pointer went since the last call, in arrow lengths.
    // `clickable`: the app asks for the hand here. `pressed`: a mouse button is down.
    void step(double dt, V2 moved, bool clickable, bool pressed) {
        if (!(dt > 0))
            return;
        dt = std::min(dt, .1);
        m_settled = false;
        m_quiet   = moved.len() > 1e-5 ? 0 : m_quiet + dt;
        const V2 speed = moved * (1 / dt);
        const int n = std::max(1, (int)std::ceil(dt * 480));
        const double h = dt / n;
        const double want = clickable || pressed ? 1.0 : m_quiet > feel.restDelay ? 0.0 : feel.moveTone;
        const double kf = 1 - std::exp(-h / .010), kv = 1 - std::exp(-h / .014);
        for (int i = 0; i < n; i++) {
            const double tau = want > m_tone ? (want > .9 ? feel.perk : feel.wake)
                : (m_quiet > feel.restDelay && m_tone < feel.moveTone + .02) ? feel.wilt : feel.sag;
            m_tone += (want - m_tone) * (1 - std::exp(-h / tau));
            // mouse reports arrive in lumps: feel the hand's movement, not the lumps
            const V2 before = m_v;
            m_vFast = m_vFast + (speed - m_vFast) * kf;
            m_v     = m_v + (m_vFast - m_v) * kv;
            V2 acc = (m_v - before) * (1 / h);
            if (const double a = acc.len(); a > 700)
                acc = acc * (700 / a);
            const double head = m_w[4];
            substep(h, acc);
            bounce(h, acc, m_w[4] - head);
        }
        double busy = 0, off = 0;
        for (int i = 0; i < LINKS; i++) {
            busy = std::max(busy, std::abs(m_w[i]));
            off  = std::max(off, std::abs(m_a[i] - lean));
        }
        if (busy < .02 && std::abs(want - m_tone) < .004 && m_v.len() < .01 && (want < .9 || off < .004) && m_quiet > feel.restDelay &&
            std::abs(m_bob) < .003 && std::abs(m_bobV) < .06) {
            if (want > .9)
                m_a.fill(lean);
            m_w.fill(0);
            m_bob = m_bobV = 0;
            m_tone = want;
            m_v = m_vFast = {};
            m_settled = true;
        }
    }

    bool   settled() const { return m_settled; }
    double tone() const { return m_tone; }

    // The leaning of the arrow at `s` (0 the end of the tail, 1 the tip), smooth over the joints.
    double angle(double s) const {
        const double shake = shown();
        const auto   link  = [&](int i) { return m_a[i] + shake * feel.along[i]; };
        double       prev = 0, prevA = link(0);
        for (int i = 0; i < LINKS; i++) {
            const double mid = (NODE[i] + NODE[i + 1]) / 2, a = link(i);
            if (s <= mid)
                return i == 0 ? a : mix(prevA, a, (s - prev) / (mid - prev));
            prev = mid;
            prevA = a;
        }
        return prevA;
    }

  private:
    Links  m_a{}, m_w{};                                    // the chain: how each link leans, and how fast that changes
    double m_bob = 0, m_bobV = 0;                           // the jiggle on top of it, the same way
    double m_tone = 1, m_quiet = 0;
    V2     m_v, m_vFast;
    bool   m_settled = false;

    // The drooping part is a weight on a spring, thrown by the hand's jerks, dragged by its travel, and set bouncing when
    // the arrow itself drops and lands. One swing for the whole part, so the tip never leads.
    void bounce(double h, V2 acc, double landed) {
        if (feel.jiggle <= 0) {
            m_bob = m_bobV = 0;
            return;
        }
        const double slack = std::clamp((1 - m_tone) / .6, 0.0, 1.0), gain = feel.jiggle * (.6 + .035 * feel.jiggle);
        const double a = acc.len(), k = (1 + 1.5 / (1 + a / 60)) / (1 + a / 260), drag = 14 / (1 + m_v.len() / 10);
        const double push = -(acc * k + m_v * drag).dot(across(m_a[5] + shown())) * gain * slack;
        const double w = mix(16, feel.hz, slack) * 6.2832;
        const double small = 1 - std::clamp((std::abs(m_bob) * w + std::abs(m_bobV)) / 1.2, 0.0, 1.0);
        const double z = mix(.9, feel.zeta + .25 * small * small, slack);
        m_bobV += -landed * std::min(1.3, feel.jiggle / 5) * slack;
        m_bobV = (m_bobV + h * (push - w * w * m_bob)) / (1 + 2 * h * z * w);
        m_bob += h * m_bobV;
    }

    // It can fly up as far as it hangs, and fold only a little past straight down, on either side: so it is an arrow in every pose.
    double shown() const {
        if (feel.jiggle <= 0)
            return 0;
        const bool   up = m_bob * (m_a[5] > 0 ? 1 : -1) < 0;
        const double most = up ? std::min(1.2, .125 + .85 * std::abs(m_a[5] - lean)) : std::clamp((3.5 - std::abs(m_a[7])) / feel.along[7], .10, .60);
        return most * std::tanh(m_bob / most);
    }

    void substep(double h, V2 acc) {
        const double t = m_tone, soft = 1 - t;
        // stiffness climbs steeply with tone, and an arrow with all of it carries no weight: it stands exactly straight
        const double k0 = mix(feel.loose / feel.floppy, feel.firm, std::pow(t, 6)), c0 = mix(feel.looseDamp, feel.firmDamp, t * t);
        const V2     g  = V2{0, feel.gravity * soft * mix(1, feel.floppy, .5)} - acc * (feel.inertia * mix(.45, 1, soft));
        const double air = feel.air * mix(.6, 1, soft) * mix(1, feel.floppy, .5);

        Links                 len{}, above{};
        std::array<V2, LINKS> dir{}, tan{}, vel{};
        double sum = 0;
        for (int i = LINKS - 1; i >= 0; i--) {
            len[i] = NODE[i + 1] - NODE[i];
            above[i] = sum += MASS[i];
            dir[i] = along(m_a[i]);
            tan[i] = across(m_a[i]);
        }
        V2 v = m_v;
        for (int i = 0; i < LINKS; i++)
            vel[i] = v = v + tan[i] * (len[i] * m_w[i]);

        double A[LINKS][LINKS], b[LINKS];
        V2 f{};
        for (int i = LINKS - 1; i >= 0; i--) {
            // weight, the hand's jerks and the air, on every node this link carries
            f = f + (g - vel[i] * air) * MASS[i];
            b[i] = f.dot(tan[i]) * len[i];
            for (int j = 0; j < LINKS; j++) {
                const double m = len[i] * len[j] * above[std::max(i, j)];
                A[i][j] = m * tan[i].dot(tan[j]);
                b[i] += m * tan[i].dot(dir[j]) * m_w[j] * m_w[j];
            }
        }
        for (int i = 0; i < LINKS; i++) {
            const double rel = m_a[i] - (i ? m_a[i - 1] : lean), rw = m_w[i] - (i ? m_w[i - 1] : 0);
            double k = k0 / feel.give[i] * 5, c = c0 / feel.give[i] * 5 * .5, torque = -k * rel;
            if (const double over = std::abs(rel) - feel.limit[i]; over > 0) {      // a joint only goes so far
                torque -= std::copysign(over * 2400, rel);
                k += 2400;
                c += 6;
            }
            torque -= c * rw + h * k * rw;
            const double s = h * c + h * h * k;
            b[i] += torque;
            A[i][i] += s;
            if (i) {
                b[i - 1] -= torque;
                A[i - 1][i - 1] += s;
                A[i][i - 1] -= s;
                A[i - 1][i] -= s;
            }
        }
        // symmetric and positive: plain elimination is enough
        for (int i = 0; i < LINKS; i++)
            for (int r = i + 1; r < LINKS; r++) {
                const double q = A[r][i] / A[i][i];
                for (int j = i; j < LINKS; j++)
                    A[r][j] -= q * A[i][j];
                b[r] -= q * b[i];
            }
        for (int i = LINKS - 1; i >= 0; i--) {
            for (int j = i + 1; j < LINKS; j++)
                b[i] -= A[i][j] * b[j];
            b[i] /= A[i][i];
        }
        for (int i = 0; i < LINKS; i++) {
            m_w[i] = std::clamp(m_w[i] + b[i] * h, -90.0, 90.0);
            m_a[i] += m_w[i] * h;
        }
    }
};

constexpr double EDGE = .16;            // how far the outline and the glow reach past both ends, in arrow lengths
constexpr int    BANDS = 24;
using Bands = std::array<double, BANDS>;

// One frame of the pointer theme's arrow, premultiplied, four bytes a pixel with the alpha last. The click point is its tip.
struct Picture {
    const uint8_t* pixels = nullptr;
    int            w = 0, h = 0;
    V2             tip, tail;          // the click point and the middle of the tail's end, in pixels
    double         tailHalf = .118;    // half the tail's width with its outline and glow, in arrow lengths
    // how far there is anything to draw to each side of the middle line, from the end of the glow to the end of the glow
    Bands          left = full(), right = full();

    static constexpr Bands full() { Bands b{}; b.fill(.62); return b; }
    static int band(double s) { return std::clamp((int)std::floor((s + EDGE) / (1 + 2 * EDGE) * BANDS), 0, BANDS - 1); }
    // BrOS's open hand: the click point is the tip of its index finger, and `tail` the middle of the wrist
    bool           hand = false, goofy = false;
    // the most of it from one row of the drawing to the next, on both sides of `s`
    static double reach(const Bands& b, double s) { return *std::max_element(b.begin() + band(s - .09), b.begin() + band(s + .09) + 1); }

    double length() const { return (tail - tip).len(); }
    // which way it goes when it goes: a hand falls as the ordinary arrow of its stance does
    double lean() const { const V2 d = tip - tail; return hand ? std::copysign(.5585, d.x) : std::atan2(d.x, -d.y); }
};

namespace detail {
    struct Corner { V2 at, from; };
    // A pixel spread over 64 bits with room above each of its four parts, so that all four are weighed at once.
    inline uint64_t load(const uint8_t* p) {
        uint32_t v;
        std::memcpy(&v, p, 4);
        return (v & 0xff) | uint64_t(v & 0xff00) << 8 | uint64_t(v & 0xff0000) << 16 | uint64_t(v & 0xff000000) << 24;
    }
    inline void store(uint8_t* p, uint64_t v) {
        const uint32_t out = uint32_t(v & 0xff) | uint32_t(v >> 8 & 0xff00) | uint32_t(v >> 16 & 0xff0000) | uint32_t(v >> 24 & 0xff000000);
        std::memcpy(p, &out, 4);
    }
    constexpr uint64_t HALF = 0x0080008000800080, PART = 0x00ff00ff00ff00ff;

    // `taps`: samples per side of an output pixel. One is enough for a picture up to twice as large as it is shown.
    inline void triangle(const Picture& p, uint8_t* out, int w, int h, const Corner& a, Corner b, Corner c, int taps) {
        double area = (b.at.x - a.at.x) * (c.at.y - a.at.y) - (b.at.y - a.at.y) * (c.at.x - a.at.x);
        if (std::abs(area) < 1e-9)
            return;
        if (area < 0) {
            std::swap(b, c);
            area = -area;
        }
        const int x0 = std::max(0, (int)std::floor(std::min({a.at.x, b.at.x, c.at.x}))), x1 = std::min(w - 1, (int)std::ceil(std::max({a.at.x, b.at.x, c.at.x})));
        const int y0 = std::max(0, (int)std::floor(std::min({a.at.y, b.at.y, c.at.y}))), y1 = std::min(h - 1, (int)std::ceil(std::max({a.at.y, b.at.y, c.at.y})));
        // each side as a plane over the output: positive inside. A shared side belongs to one of its two triangles
        struct Side { double dx, dy, k; bool owns; double per; };
        const auto side = [](V2 p0, V2 p1) {
            return Side{-(p1.y - p0.y), p1.x - p0.x, (p1.y - p0.y) * p0.x - (p1.x - p0.x) * p0.y, p1.y < p0.y || (p1.y == p0.y && p1.x > p0.x),
                        p1.y == p0.y ? 0 : 1 / (p1.y - p0.y)};
        };
        const Side s[3] = {side(b.at, c.at), side(c.at, a.at), side(a.at, b.at)};
        // and the place in the picture, which changes evenly across the triangle
        const V2 fx = (a.from * s[0].dx + b.from * s[1].dx + c.from * s[2].dx) * (1 / area);
        const V2 fy = (a.from * s[0].dy + b.from * s[1].dy + c.from * s[2].dy) * (1 / area);
        const V2 f0 = (a.from * s[0].k + b.from * s[1].k + c.from * s[2].k) * (1 / area) - V2{.5, .5};
        // in 65536ths of a picture's pixel, a sample at a time
        const auto fixed = [](double v) { return (int64_t)(v * 65536 + (v < 0 ? -.5 : .5)); };
        const int64_t du = fixed(fx.x / taps), dv = fixed(fx.y / taps), eu = fixed(fy.x / taps), ev = fixed(fy.y / taps);
        const int64_t farU = int64_t(p.w - 1) << 16, farV = int64_t(p.h - 1) << 16;
        const size_t  row  = size_t(p.w) * 4;
        for (int y = y0; y <= y1; y++) {
            // the stretch of this row that is inside all three sides
            int from = x0, to = x1;
            for (const Side& e : s) {
                const double v = e.dy * (y + .5) + e.k;
                if (e.dx == 0) {
                    if (v < 0 || (v == 0 && !e.owns))
                        to = -1;
                    continue;
                }
                const double x  = std::clamp(v * e.per - .5, -1e6, 1e6);
                const int    in = (int)x;                                               // toward zero
                if (e.dx > 0) {
                    const int lo = in + (in < x);
                    from         = std::max(from, lo == x && !e.owns ? lo + 1 : lo);
                } else {
                    const int hi = in - (in > x);
                    to           = std::min(to, hi == x && !e.owns ? hi - 1 : hi);
                }
            }
            if (from > to)
                continue;
            uint8_t* d = out + (size_t(y) * w + from) * 4;
            const V2 start = f0 + fx * (from + .5 / taps) + fy * (y + .5 / taps);
            int64_t  u0 = fixed(start.x), v0 = fixed(start.y);
            for (int x = from; x <= to; x++, d += 4, u0 += du * taps, v0 += dv * taps) {
                uint64_t px = 0;
                for (int n = 0; n < taps * taps; n++) {
                    const int64_t u = u0 + du * (n % taps) + eu * (n / taps), v = v0 + dv * (n % taps) + ev * (n / taps);
                    if (u < 0 || v < 0 || u >= farU || v >= farV) {                      // over the picture's rim, beyond which is nothing
                        const int64_t cx = u >> 16, cy = v >> 16;
                        if (cx < -1 || cy < -1 || cx >= p.w || cy >= p.h)
                            continue;
                        const auto     at = [&](int64_t x, int64_t y) { return x < 0 || y < 0 || x >= p.w || y >= p.h ? 0 : load(p.pixels + y * row + x * 4); };
                        const uint64_t ax = u >> 8 & 255, ay = v >> 8 & 255;
                        const uint64_t top = ((at(cx, cy) * (256 - ax) + at(cx + 1, cy) * ax + HALF) >> 8) & PART;
                        const uint64_t low = ((at(cx, cy + 1) * (256 - ax) + at(cx + 1, cy + 1) * ax + HALF) >> 8) & PART;
                        px += ((top * (256 - ay) + low * ay + HALF) >> 8) & PART;
                        continue;
                    }
                    const uint8_t *t = p.pixels + (v >> 16) * row + (u >> 16) * 4, *b = t + row;
                    if (!(t[3] | t[7] | b[3] | b[7]))
                        continue;
                    const uint64_t ax = u >> 8 & 255, ay = v >> 8 & 255;
                    const uint64_t top = ((load(t) * (256 - ax) + load(t + 4) * ax + HALF) >> 8) & PART, low = ((load(b) * (256 - ax) + load(b + 4) * ax + HALF) >> 8) & PART;
                    px += ((top * (256 - ay) + low * ay + HALF) >> 8) & PART;
                }
                if (taps > 1)
                    px = ((px * (65536 / (taps * taps) >> 8) + HALF) >> 8) & PART;
                const uint64_t alpha = px >> 48;
                if (!alpha)
                    continue;
                if (d[3]) {
                    px += ((load(d) * (256 - alpha - (alpha >> 7)) + HALF) >> 8) & PART;
                    const uint64_t over = px & ~PART;                                   // rounding can go one too far
                    px = (px | (over - (over >> 8))) & PART;
                }
                store(d, px);
            }
        }
    }
}

// The open hand of every BrOS look, on the 64 by 64 sheet it was drawn on (fit/cursors/shapes_sharp.py and shapes.py,
// hand_open). Mirrored in the goofy stance.
namespace hand {
    constexpr double SHEET = 64, KNUCKLES = 32.5;
    constexpr V2     WRIST{35.2, 59};
    struct Finger { double x, tipX, tipY, half, late; };                    // its middle at the knuckles, its tip and half its width
    constexpr std::array<Finger, 4> FINGERS = {{{24.2, 20, 10, 4.2, 1}, {31.5, 31, 6.5, 4.3, .95}, {38.6, 41.5, 9.5, 4.2, .9}, {46.15, 50, 17.5, 3.7, .85}}};
    inline double middle(const Finger& f, double y) { return f.x + (f.tipX - f.x) * (KNUCKLES - y) / (KNUCKLES - f.tipY); }
    // Where one finger ends and the next begins: halfway, and past the tip of the shorter one all of it is the longer one's.
    // Left of the index finger is the thumb, and above the thumb nothing.
    inline double left(int i, double y) {
        if (i == 0)
            return y > 27 ? 15.5 : std::max(-1.0, 15.5 - (27 - y) * 4);
        const Finger &a = FINGERS[i - 1], &b = FINGERS[i];
        const double  halfway = (middle(a, y) + a.half + middle(b, y) - b.half) / 2;
        const double  past = std::clamp((std::max(a.tipY, b.tipY) - 1.8 - y) * 1.5, 0.0, 6.0);
        return a.tipY > b.tipY ? halfway - past : halfway + past;
    }
    inline double right(int i, double y) { return i < 3 ? left(i + 1, y) : SHEET + 1; }
    // The rows it is drawn in, from below the wrist up. Neighbors share them, so nothing is missing between two fingers.
    constexpr std::array<double, 22> ROWS = {65, 59, 53, 47, 41, 36.5, KNUCKLES, 29.75, 27, 24.9, 22.875, 20, 17.5, 15.7, 13, 10.5, 8.2, 6.2, 4.2, 2, .5, -1};
    constexpr int                    FIRST = 6, THUMB = 10;                 // the knuckles, and the top of the thumb's part
    // An arrow has one joint after the other and a hand does not: it goes along with the arrow's motion, but only so far.
    constexpr double PALM = .34, PALM_MOST = .60, FINGER = 1.1, FINGER_MOST = 1.45;
}

// Draws the open hand. The palm and thumb are one sheet that leans over from the wrist, and every finger a strip of its own.
inline void drawHand(const Arrow& arrow, const Picture& p, uint8_t* out, int w, int h, V2 hot, double scale, int taps) {
    using namespace hand;
    const double unit = p.w / SHEET, m = p.goofy ? -1 : 1;
    const auto   from = [&](double x, double y) { return V2{(p.goofy ? SHEET - x : x) * unit, y * unit}; };
    const auto   turned = [&](double a, double x, double y) {               // a way across the sheet, turned by `a` on the screen
        x *= m;
        return V2{x * std::cos(a) - y * std::sin(a), x * std::sin(a) + y * std::cos(a)} * (unit * scale);
    };
    const auto bend  = [&](double s) { return arrow.angle(s) - arrow.lean; };
    const auto least = [](double v, double most) { return most * std::tanh(v / most); };
    const double palm = least(PALM * bend(.45), PALM_MOST);
    const auto   side = [&](double x0, double x1, double x2, double x3, double y, auto&& at, detail::Corner* row) {
        const double x[4] = {x0, x1, x2, x3};
        for (int i = 0; i < 4; i++)
            row[i] = {at(x[i], y), from(x[i], y)};
    };
    const auto fill = [&](const detail::Corner* a, const detail::Corner* b) {
        for (int c = 0; c < 3; c++) {
            detail::triangle(p, out, w, h, a[c], a[c + 1], b[c], taps);
            detail::triangle(p, out, w, h, b[c], a[c + 1], b[c + 1], taps);
        }
    };

    // the palm's middle line, from below the wrist to above the thumb. It leans evenly up to the knuckles
    const auto lean = [&](double y) { return palm * std::clamp((WRIST.y - y) / (WRIST.y - KNUCKLES), 0.0, 1.0); };
    const V2   base = hot + (p.tail - p.tip) * scale;                       // the wrist never leaves this place
    const auto line = [&](double y) {                                       // the middle of the palm at this height
        const int n  = 8;
        V2        at = base;
        for (int i = 0; i < n; i++)
            at = at + turned(lean(WRIST.y + (y - WRIST.y) * (i + .5) / n), 0, (y - WRIST.y) / n);
        return at;
    };
    detail::Corner last[4], next[4];
    const auto palmRow = [&](double y, double end, detail::Corner* row) {
        const V2     mid = line(y);
        const double a   = lean(y);
        side(-1, mix(-1, end, .34), mix(-1, end, .67), end, y, [&](double x, double) { return mid + turned(a, x - WRIST.x, 0); }, row);
    };
    for (int i = 0; i <= THUMB; i++) {
        palmRow(ROWS[i], i > FIRST ? left(0, ROWS[i]) : SHEET + 1, next);
        if (i)
            fill(last, next);
        if (i == FIRST)
            palmRow(KNUCKLES, left(0, KNUCKLES), next);                     // above them the thumb alone
        std::copy(next, next + 4, last);
    }

    const V2 knuckles = line(KNUCKLES);
    for (int f = 0; f < 4; f++) {
        const Finger& finger = FINGERS[f];
        const double  tipLean = palm + least(FINGER * bend(finger.late), FINGER_MOST) * (1 - PALM);
        const double  slope = (finger.tipX - finger.x) / (KNUCKLES - finger.tipY);
        V2            at = knuckles + turned(palm, finger.x - WRIST.x, 0);
        const auto    a  = [&](double y) {
            const double t = std::clamp((KNUCKLES - y) / (KNUCKLES - finger.tipY), 0.0, 1.0);
            return mix(palm, tipLean, t * (1.6 - .6 * t));
        };
        for (size_t j = FIRST; j < ROWS.size() && ROWS[j] > finger.tipY - 11; j++) {
            const double y = ROWS[j], lean = a(y), mid = middle(finger, y), x0 = left(f, y), x3 = right(f, y);
            if (j > FIRST) {
                const double step = ROWS[j - 1] - y;
                at = at + turned(a(y + step / 2), slope * step, -step);
            }
            side(x0, mix(x0, x3, .33), mix(x0, x3, .67), x3, y, [&](double x, double) { return at + turned(lean, x - mid, 0); }, next);
            if (j > FIRST)
                fill(last, next);
            std::copy(next, next + 4, last);
        }
    }
}

// Draws the arrow in its present pose into `out` (premultiplied, w x h, cleared first).
// `hot`: where the true pointer position is in `out`. `scale`: output pixels per pixel of the picture.
inline void draw(const Arrow& arrow, const Picture& p, uint8_t* out, int w, int h, V2 hot, double scale) {
    const int    taps = std::clamp((int)std::ceil(.5 / scale), 1, 4);
    std::memset(out, 0, size_t(w) * h * 4);
    if (p.hand)
        return drawHand(arrow, p, out, w, h, hot, scale, taps);
    const double L = p.length(), size = L * scale;
    const V2     up = (p.tip - p.tail) * (1 / L), side{-up.y, up.x};
    const V2     base = hot - (p.tip - p.tail) * scale;                     // the end of the tail never leaves this place
    const double turn = p.lean() - arrow.lean;

    // the middle line of the bent arrow. A slack tail is a little longer; a firm one is the ordinary arrow's
    const double slack = 1 - std::clamp(arrow.tone(), 0.0, 1.0);
    constexpr int STEPS = 48;
    struct Point { V2 at, along, across; };
    std::array<Point, STEPS + 1> line;
    double before = 0;
    for (int i = 0; i <= STEPS; i++) {
        const double s = i / (double)STEPS, a = arrow.angle(s) + turn;
        line[i] = {base, along(a), across(a)};
        if (i)
            line[i].at = line[i - 1].at + along((a + before) / 2) * (size / STEPS * (s <= TAIL ? 1 + .34 * slack : 1));
        before = a;
    }
    // a point `s` along and `u` beside the middle, bent. Below `from` it carries straight on: that is the barbs and the glow
    const auto bent = [&](double s, double u, double from) {
        const double t = std::clamp(s, from, 1.0), f = t * STEPS;
        const int    i = std::min((int)f, STEPS - 1);
        const Point &a = line[i], &b = line[i + 1];
        const double q = f - i, r = 1 - q;
        return a.at * r + b.at * q + (a.along * r + b.along * q) * ((s - t) * size) + (a.across * r + b.across * q) * (u * size);
    };
    // One stretch of the picture, `inner` to `outer` beside the middle line. Only what has anything in it is drawn.
    const auto strip = [&](double s0, double s1, int rows, int cols, double from, auto&& inner, auto&& outer) {
        detail::Corner last[8], next[8];
        for (int r = 0; r <= rows; r++) {
            const double s = mix(s0, s1, r / (double)rows), u0 = inner(s), u1 = outer(s);
            for (int c = 0; c <= cols; c++) {
                const double u = mix(u0, u1, c / (double)cols);
                next[c] = {bent(s, u, from), p.tail + up * (s * L) + side * (u * L)};
            }
            for (int c = 0; r && c < cols; c++) {
                detail::triangle(p, out, w, h, last[c], last[c + 1], next[c], taps);
                detail::triangle(p, out, w, h, next[c], last[c + 1], next[c + 1], taps);
            }
            std::copy(next, next + cols + 1, last);
        }
    };
    const auto   to    = [&](double sign) { return [&p, sign](double s) { return sign * p.reach(sign < 0 ? p.left : p.right, s); }; };
    const double half  = p.tailHalf, apart = 1 + .4 * slack;
    strip(-EDGE, TAIL + .02, 12, 2, 0, [&](double) { return -half; }, [&](double) { return half; });        // the tail
    for (const double sign : {-1.0, 1.0}) {                                                                 // the barbs, which turn with the head
        const auto beside = [&](double k) { return [=](double s) { return sign * std::max(half * k, std::abs(to(sign)(s))); }; };
        strip(-EDGE, .27, 5, 2, TAIL, [&](double) { return sign * half * apart; }, beside(apart));          // (a bent tail keeps its glow to itself)
        strip(.27, TAIL, 1, 2, TAIL, [&](double) { return sign * half; }, beside(1));
    }
    strip(TAIL, 1 + EDGE, 16, 4, TAIL, to(-1), to(1));                                                      // the head
}

// BrOS's open hand, if this is one: its index finger is where the click point is, and every finger, the thumb, the palm and
// the empty places around them are where they were drawn. Nothing else is taken for one.
inline std::optional<Picture> readHand(const uint8_t* pixels, int w, int h, V2 hot) {
    const double unit = w / hand::SHEET, slack = 1.2 + .5 * unit;
    const bool   goofy = hot.x > w / 2.;
    const double x     = goofy ? w - 1 - hot.x : hot.x;
    if (w != h || std::abs(x - (18.3 * unit - .5)) > slack || hot.y < 8.5 * unit - .5 - slack || hot.y > 11 * unit - .5 + slack)
        return std::nullopt;
    const auto ink = [&](V2 at) {                                           // how solid it is around here, 0 to 1
        const double cx = (goofy ? hand::SHEET - at.x : at.x) * unit, cy = at.y * unit, r = std::max(1.0, unit);
        double       sum = 0, n = 0;
        for (int y = std::max(0, (int)(cy - r)); y <= std::min(h - 1, (int)(cy + r)); y++)
            for (int x = std::max(0, (int)(cx - r)); x <= std::min(w - 1, (int)(cx + r)); x++, n++)
                sum += pixels[(size_t(y) * w + x) * 4 + 3];
        return n > 0 ? sum / n / 255 : 0;
    };
    constexpr std::array<V2, 11> SOLID = {{{21.5, 17}, {23.3, 27}, {31.1, 13}, {31.4, 25}, {41, 15}, {39.5, 25}, {49, 22}, {47, 29}, {13.5, 39}, {34, 45}, {34, 54}}};
    constexpr std::array<V2, 5>  EMPTY = {{{6, 18}, {60, 46}, {6, 57}, {60, 7}, {8, 5}}};
    for (const V2 at : SOLID)
        if (ink(at) < .5)
            return std::nullopt;
    for (const V2 at : EMPTY)
        if (ink(at) > .35)
            return std::nullopt;
    Picture p{pixels, w, h, hot + V2{.5, .5}, {(goofy ? hand::SHEET - hand::WRIST.x : hand::WRIST.x) * unit, hand::WRIST.y * unit}};
    p.hand  = true;
    p.goofy = goofy;
    return p;
}

// Reads an arrow off a pointer picture whose click point is `hot`: where its tail ends and how wide that is. Nothing if
// this is not an arrow with a tail (another hand, a cross, a bare triangle). Any theme's arrow does, leaning either way.
inline std::optional<Picture> read(const uint8_t* pixels, int w, int h, V2 hot) {
    if (const auto hand = readHand(pixels, w, h, hot))
        return hand;
    const V2   tip     = hot + V2{.5, .5};                                  // the middle of that pixel
    const auto eachInk = [&](auto&& fn) {
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++)
                if (pixels[(size_t(y) * w + x) * 4 + 3] >= 128)
                    fn(V2{x + .5, y + .5} - tip);
    };
    V2     sum{};
    double n = 0;
    eachInk([&](V2 d) { sum = sum + d; n++; });
    if (n < 24 || sum.len() < n * 2)
        return std::nullopt;
    // both sides weigh about the same, so the middle line runs near the center of weight, and the far end of the tail settles it
    V2     down = sum * (1 / sum.len());
    double length = 0;
    for (int pass = 0; pass < 2; pass++) {
        length = 0;
        eachInk([&](V2 d) { length = std::max(length, std::abs(d.dot(V2{-down.y, down.x})) < sum.len() / n * .2 ? d.dot(down) + .5 : 0); });
        V2     end{};
        double m = 0;
        eachInk([&](V2 d) {
            if (d.dot(down) > length * .92 && std::abs(d.dot(V2{-down.y, down.x})) < length * .2) {
                end = end + d;
                m++;
            }
        });
        if (m == 0 || end.len() < 8 * m)
            return std::nullopt;
        down = end * (1 / end.len());
    }
    const V2 side{-down.y, down.x};
    // how far it reaches to each side, along its length: slim at the tail, wide at the barbs, a point at the tip
    std::array<double, 20> left{}, right{};
    eachInk([&](V2 d) {
        const int at = (int)std::floor((1 - d.dot(down) / length) * 20);
        if (at < 0 || at > 19)
            return;
        left[at]  = std::max(left[at], -d.dot(side) / length);
        right[at] = std::max(right[at], d.dot(side) / length);
    });
    const auto   most = [](const std::array<double, 20>& a, int from, int to) { return *std::max_element(a.begin() + from, a.begin() + to); };
    const double tail = std::max(most(left, 1, 3), most(right, 1, 3)), headL = most(left, 3, 13), headR = most(right, 3, 13);
    if (tail < .02 || tail > .2 || std::max(headL, headR) < std::max(.22, tail * 1.6) || std::abs(headL - headR) > .3 || std::max(most(left, 18, 20), most(right, 18, 20)) > .2)
        return std::nullopt;
    Picture p{pixels, w, h, tip, tip + down * (length * .96), std::max(.118, tail + .03), {}, {}};     // (the outline is not the arrow)
    // the glow of another frame may reach a little further
    p.left.fill(.03);
    p.right.fill(.03);
    const double L = p.length();
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++)
            if (pixels[(size_t(y) * w + x) * 4 + 3]) {
                const V2     d = V2{x + .5, y + .5} - p.tail;
                const double s = -d.dot(down) / L, u = -d.dot(side) / L;            // (`side` is the drawing's, turned around)
                auto&        b = u < 0 ? p.left : p.right;
                for (const double near : {s - 1 / L, s + 1 / L})
                    b[Picture::band(near)] = std::clamp(std::abs(u) + 2 / L + .02, b[Picture::band(near)], .62);
            }
    return p;
}

}  // namespace floppy
