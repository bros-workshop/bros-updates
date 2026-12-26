// Silk and Sleeve: a window as a scarf. The cloth (position based, 60 key frames a second) and how it is drawn.
#include "../Silk.hpp"
#include "../Pass.hpp"
#include "../Weave.hpp"

#include <GLES3/gl32.h>
#if defined(__SSE2__)
#include <xmmintrin.h>
#endif
#include <algorithm>
#include <cmath>
#include <cstring>

namespace drip {

using burn::buildProgram;
using burn::drawRect;
using burn::setCommonUniforms;

namespace {

constexpr float settle = .45f; // closing: the dust that is still in the air when the silk is gone
constexpr float lead = .03f;   // opening: the glint comes first
constexpr float pi = 3.14159265f;

float smooth(float a, float b, float x) {
    const float t = std::clamp((x - a) / (b - a), 0.f, 1.f);
    return t * t * (3.f - 2.f * t);
}

float clothSeconds(float seed, bool open, bool quiet) {
    const float whole = defaultDuration(open ? Kind::SILK : Kind::SLEEVE) * silkLength(seed, open, quiet);
    return whole - (open ? lead : quiet ? .12f : settle);
}

} // namespace

// ------------------------------------------------------------------------------------------------ the run

Trick trickOf(float seed, bool open, bool quiet) {
    if (quiet) return Trick::SLEEVE;
    // The dove comes about once in fourteen, and never on the way in: nobody waits for a bird to open a window.
    constexpr float closing[] = {.24f, .42f, .60f, .76f, .93f, 1.01f}, opening[] = {.30f, .52f, .70f, .86f, 1.01f, 1.01f};
    const float*    upTo = open ? opening : closing;
    for (int i = 0; i < int(Trick::COUNT); ++i)
        if (seed < upTo[i]) return Trick(i);
    return Trick::SLEEVE;
}

float silkLength(float seed, bool open, bool quiet) {
    if (quiet) return open ? .80f : .62f;
    switch (trickOf(seed, open, quiet)) {
        case Trick::CORNER: return 1.04f;
        case Trick::FLOURISH: return open ? 1.28f : 1.18f;
        case Trick::TWIRL: return open ? 1.16f : 1.10f;
        case Trick::KNOTS: return open ? 1.36f : 1.26f;
        case Trick::DOVE: return 1.62f;
        default: return 1.f;
    }
}

SilkRun silkRun(Kind k, const FrameInput& in) {
    SilkRun     r;
    const float s = std::max(in.scale, .25f);
    r.seed = in.seed;
    r.open = k == Kind::SILK;
    r.quiet = in.quietSilk;
    r.seconds = clothSeconds(in.seed, r.open, r.quiet);
    const Luck  luck{r.quiet ? quietSilkSeed : in.seed};
    const float w = in.box[2] / s, h = in.box[3] / s;
    r.size[0] = w;
    r.size[1] = h;
    const bool met = in.caught;
    // Where it is caught: under the pointer if that is on the window.
    float u = met ? std::clamp(in.impact[0], .02f, .98f) : luck.in(21, .22f, .78f);
    float v = met ? std::clamp(in.impact[1], .02f, .98f) : luck.in(22, .26f, .74f);
    if (in.pointed) {
        r.to[0] = in.point[0];
        r.to[1] = in.point[1];
    } else if (in.pulled) { // the way the hand was going
        const float far = .42f * std::min(w, h) + 120.f;
        r.to[0] = u * w + std::cos(in.slashAngle) * far;
        r.to[1] = v * h + std::sin(in.slashAngle) * far;
    } else if (met) { // up your own sleeve
        r.to[0] = u * w;
        r.to[1] = v * h;
    } else { // out of thin air, a little above the window
        r.to[0] = luck.in(23, .15f, .85f) * w;
        r.to[1] = -.10f * h - 50.f;
    }
    if (!in.pointed) { // never where nobody can see it
        for (int i = 0; i < 2; ++i) {
            const float edge = 36.f, lo = edge - in.box[i] / s, hi = (in.fbSize[i] - in.box[i]) / s - edge;
            if (hi > lo) r.to[i] = std::clamp(r.to[i], lo, hi);
        }
    }
    if (trickOf(in.seed, r.open, r.quiet) == Trick::CORNER) {
        u = r.to[0] > .5f * w ? .985f : .015f;
        v = r.to[1] > .5f * h ? .985f : .015f;
    }
    r.from[0] = u * w;
    r.from[1] = v * h;
    return r;
}

void silkBounds(Kind k, const FrameInput& in, float out[4]) {
    // The window, the point, and room for the cloth to swing between them.
    const SilkRun r = silkRun(k, in);
    const float   s = std::max(in.scale, .25f), room = .16f * std::min(r.size[0], r.size[1]) + 90.f;
    const float   lo[2] = {std::min(0.f, r.to[0]) - room, std::min(0.f, r.to[1]) - room};
    const float   hi[2] = {std::max(r.size[0], r.to[0]) + room, std::max(r.size[1], r.to[1]) + room};
    for (int i = 0; i < 2; ++i) {
        const float a = std::clamp(in.box[i] + lo[i] * s, 0.f, in.fbSize[i]), b = std::clamp(in.box[i] + hi[i] * s, 0.f, in.fbSize[i]);
        out[i] = a;
        out[i + 2] = b - a;
    }
    if (trickOf(in.seed, r.open, r.quiet) == Trick::DOVE) { // it leaves over the top
        out[3] += out[1];
        out[1] = 0.f;
        out[0] = 0.f;
        out[2] = in.fbSize[0];
    }
}

// ------------------------------------------------------------------------------------------------ the cloth

namespace {

// Four knots at a time. GCC and Clang turn this into whatever the machine has.
typedef float four __attribute__((vector_size(16)));
inline four load(const float* p) { four v; std::memcpy(&v, p, sizeof v); return v; }
inline void keep(float* p, four v) { std::memcpy(p, &v, sizeof v); }
inline four all(float v) { return four{v, v, v, v}; }
inline four least(four a, four b) { return a < b ? a : b; }
inline four most(four a, four b) { return a > b ? a : b; }
inline four overRoot(four v) { // 1 / sqrt, good to a few parts in ten million
#if defined(__SSE2__)
    const four r = (four)_mm_rsqrt_ps((__m128)v);
    return .5f * r * (3.f - v * r * r);
#else
    return four{1.f / std::sqrt(v[0]), 1.f / std::sqrt(v[1]), 1.f / std::sqrt(v[2]), 1.f / std::sqrt(v[3])};
#endif
}

struct Line { float *x, *y, *z; };

// How far four threads are from their length: what to add at one end and take from the other.
inline void pull(four u, four v, four w, four rest, four give, bool push, four out[3]) {
    four c = 1.f - rest * overRoot(u * u + v * v + w * w + 1e-6f);
    if (push) c = least(c, all(0.f));
    c *= give;
    out[0] = u * c; out[1] = v * c; out[2] = w * c;
}
inline void pull(const Line& a, const Line& b, int i, four rest, four give, bool push, four out[3]) {
    pull(load(b.x + i) - load(a.x + i), load(b.y + i) - load(a.y + i), load(b.z + i) - load(a.z + i), rest, give, push, out);
}

typedef int pick __attribute__((vector_size(16)));
inline four evens(four a, four b) { return __builtin_shufflevector(a, b, 0, 2, 4, 6); }
inline four odds(four a, four b) { return __builtin_shufflevector(a, b, 1, 3, 5, 7); }

// One pass over every thread of a sheet: along the rows, down the columns, both diagonals, and a little stiffness so
// folds stay round. Threads that are done together share no knot: along a row it is every other one, then the rest.
// (All of them at once overshoots, and with one pass a step that feeds itself.) Rows are padded, so nothing has to be
// done one by one.
void tense(float* X, float* Y, float* Z, const SilkCloth::Sheet& s, bool up) {
    const float dx = s.w / float(s.nx - 1), dy = s.h / float(s.ny - 1), dd = std::sqrt(dx * dx + dy * dy);
    auto        line = [&](int j, int i = 0) { const int k = s.first + j * s.row + i; return Line{X + k, Y + k, Z + k}; };
    auto        pair = [&](const Line& a, const Line& b, int n, float rest, float give, bool push) {
        const four r = all(rest), g = all(give);
        four       d[3];
        int        i = 0;
        for (; i + 4 <= n; i += 4) {
            pull(a, b, i, r, g, push, d);
            keep(a.x + i, load(a.x + i) + d[0]); keep(a.y + i, load(a.y + i) + d[1]); keep(a.z + i, load(a.z + i) + d[2]);
            keep(b.x + i, load(b.x + i) - d[0]); keep(b.y + i, load(b.y + i) - d[1]); keep(b.z + i, load(b.z + i) - d[2]);
        }
        if (i == n) return;
        pull(a, b, i, r, g, push, d);
        for (int k = 0; i < n; ++i, ++k) {
            a.x[i] += d[0][k]; a.y[i] += d[1][k]; a.z[i] += d[2][k];
            b.x[i] -= d[0][k]; b.y[i] -= d[1][k]; b.z[i] -= d[2][k];
        }
    };
    four        ex[40], ey[40], ez[40];
    const four  one = all(dx), three = all(3.f * dx), half = all(.5f), loose = all(.06f);
    for (int r = 0; r < s.ny; ++r) {
        const int  j = up ? s.ny - 1 - r : r;
        const Line a = line(j);
        for (const int odd : {0, 1}) {
            const Line e = line(j, odd);
            const int  n = (s.nx - odd) / 2;
            for (int i = 0; i < n; i += 4) {
                const int  k = i * 2;
                const four x0 = load(e.x + k), x1 = load(e.x + k + 4), y0 = load(e.y + k), y1 = load(e.y + k + 4), z0 = load(e.z + k), z1 = load(e.z + k + 4);
                const pick here = pick{i, i + 1, i + 2, i + 3} < n;
                four       d[3];
                pull(odds(x0, x1) - evens(x0, x1), odds(y0, y1) - evens(y0, y1), odds(z0, z1) - evens(z0, z1), one, here ? half : all(0.f), false, d);
                auto put = [&](float* p, four a, four b, four c) {
                    keep(p, a + __builtin_shufflevector(c, -c, 0, 4, 1, 5));
                    keep(p + 4, b + __builtin_shufflevector(c, -c, 2, 6, 3, 7));
                };
                put(e.x + k, x0, x1, d[0]);
                put(e.y + k, y0, y1, d[1]);
                put(e.z + k, z0, z1, d[2]);
            }
        }
        {
            const Line b = line(j, 3);
            const int  n = s.nx - 3, blocks = (n + 3) / 4;
            for (int i = 0; i < blocks; ++i) {
                const pick here = pick{i * 4, i * 4 + 1, i * 4 + 2, i * 4 + 3} < n;
                four       d[3];
                pull(a, b, i * 4, three, here ? loose : all(0.f), true, d);
                ex[i] = d[0]; ey[i] = d[1]; ez[i] = d[2];
            }
            for (int i = 0; i < blocks; ++i) {
                const int k = i * 4;
                keep(a.x + k, load(a.x + k) + ex[i]); keep(a.y + k, load(a.y + k) + ey[i]); keep(a.z + k, load(a.z + k) + ez[i]);
            }
            for (int i = 0; i < blocks; ++i) {
                const int k = i * 4;
                keep(b.x + k, load(b.x + k) - ex[i]); keep(b.y + k, load(b.y + k) - ey[i]); keep(b.z + k, load(b.z + k) - ez[i]);
            }
        }
        const int next = up ? j - 1 : j + 1, third = up ? j - 3 : j + 3;
        if (next >= 0 && next < s.ny) {
            pair(a, line(next), s.nx, dy, .5f, false);
            pair(a, line(next, 1), s.nx - 1, dd, .3f, false);
            pair(line(j, 1), line(next), s.nx - 1, dd, .3f, false);
        }
        if (third >= 0 && third < s.ny) pair(a, line(third), s.nx, dy * 3.f, .05f, true);
    }
}

} // namespace

namespace {
int padded(int n) { return ((n + 3) & ~3) + 8; }
}

SilkCloth::SilkCloth(const SilkRun& run) : m_run(run) {
    const float w = std::max(run.size[0], 24.f), h = std::max(run.size[1], 24.f);
    const float cell = std::clamp(std::sqrt(w * h / 2300.f), 8.f, 60.f);
    Sheet       window;
    window.nx = std::clamp(int(std::round(w / cell)) + 1, 10, 110);
    window.ny = std::clamp(int(std::round(h / cell)) + 1, 10, 80);
    window.w = w;
    window.h = h;
    window.row = padded(window.nx);
    m_sheets.push_back(window);
    m_knots = window.row * window.ny;
    if (trickOf(run.seed, run.open, run.quiet) == Trick::KNOTS) {
        const float side = std::clamp(.13f * std::sqrt(w * h) + 50.f, 80.f, 190.f);
        for (int i = 0; i < smallScarves; ++i) {
            Sheet s;
            s.nx = s.ny = 11;
            s.row = padded(s.nx);
            s.w = s.h = side;
            s.first = m_knots;
            s.dye = i + 1;
            m_sheets.push_back(s);
            m_knots += s.row * s.ny;
        }
    }
    m_keys = std::max(8, int(std::ceil(run.seconds * rate)) + 1);
    m_frames.resize(size_t(m_keys) * m_knots * 4);
    m_reach.resize(m_keys);
    m_onward.resize(m_keys);
    m_before.resize(m_keys);
    m_speed.resize(m_keys);
    eye[0] = .5f * (.5f * w + run.to[0]);
    eye[1] = .5f * (.5f * h + run.to[1]);
    const float travel = std::hypot(run.to[0] - run.from[0], run.to[1] - run.from[1]);
    m_arrive = std::min(.42f, .16f + travel / 3800.f);
    const Trick trick = trickOf(run.seed, run.open, run.quiet);
    if (trick == Trick::FLOURISH) m_arrive = std::max(m_arrive, .30f) + .16f;
    if (trick == Trick::TWIRL) m_arrive = std::max(m_arrive, .26f);
    m_arrive = std::min(m_arrive, (trick == Trick::KNOTS ? .40f : run.open ? .54f : .62f) * run.seconds);
    m_gone = run.seconds - .10f;
    if (trick == Trick::DOVE) m_gone = std::min(m_gone, .82f); // the rest of the time is the bird's
}

SilkCloth::~SilkCloth() = default;

void SilkCloth::start() {
    try {
        m_thread = std::jthread([this](std::stop_token stop) { work(stop); });
    } catch (...) { work({}); }
}

void SilkCloth::wait() const {
    for (int have = m_ready.load(std::memory_order_acquire); have < m_keys; have = m_ready.load(std::memory_order_acquire)) m_ready.wait(have);
}

bool SilkCloth::has(float seconds) const {
    return m_ready.load(std::memory_order_acquire) >= std::min(m_keys, int(std::max(0.f, seconds) * rate) + 2);
}

void SilkCloth::work(const std::stop_token& stop) {
    const Luck  luck{m_run.quiet ? quietSilkSeed : m_run.seed};
    const Trick trick = trickOf(m_run.seed, m_run.open, m_run.quiet);
    const float w = m_sheets[0].w, h = m_sheets[0].h, big = std::sqrt(w * h) / 775.f, soft = std::sqrt(big);
    const float C[2] = {m_run.from[0], m_run.from[1]}, Q[2] = {m_run.to[0], m_run.to[1]};
    const float calm = m_run.quiet ? .55f : 1.f;

    auto& k = m_k;
    for (auto* v : {&k.x, &k.y, &k.z, &k.ox, &k.oy, &k.oz, &k.rx, &k.ry, &k.far}) v->assign(m_knots, 0.f);
    float     far[2] = {C[0] < .5f * w ? w : 0.f, C[1] < .5f * h ? h : 0.f}; // the corner that goes last
    const int lastCorner = (far[1] > 0.f ? (m_sheets[0].ny - 1) * m_sheets[0].row : 0) + (far[0] > 0.f ? m_sheets[0].nx - 1 : 0);
    float     length = 0.f;
    for (size_t n = 0; n < m_sheets.size(); ++n) {
        const Sheet& s = m_sheets[n];
        const float  base = length;
        // The small scarves wait behind the window, folded over each other at the corner that goes last.
        const float in[2] = {far[0] > 0.f ? -1.f : 1.f, far[1] > 0.f ? -1.f : 1.f}, turn = n % 2 ? 1.f : -1.f, start = n % 2 ? 0.f : 1.f;
        for (int j = 0; j < s.ny; ++j)
            for (int i = 0; i < s.nx; ++i) {
                const int   a = s.first + j * s.row + i;
                const float u = s.w * float(i) / float(s.nx - 1), v = s.h * float(j) / float(s.ny - 1);
                if (n == 0) {
                    k.rx[a] = k.x[a] = u;
                    k.ry[a] = k.y[a] = v;
                    k.far[a] = std::hypot(u - C[0], v - C[1]);
                } else {
                    k.rx[a] = C[0] + u;
                    k.ry[a] = C[1] + v;
                    k.x[a] = far[0] + in[0] * (start * s.w + turn * u);
                    k.y[a] = far[1] + in[1] * (start * s.h + turn * v);
                    k.z[a] = -7.f * float(n);
                    k.far[a] = base + std::hypot(u, v);
                }
                length = std::max(length, k.far[a]);
            }
    }
    k.ox = k.x; k.oy = k.y; k.oz = k.z;
    m_length = length;
    struct Held { float far, u, v; int at; };
    std::vector<Held> held; // the ones that go through the point first come first
    float             widest = 0.f;
    for (const Sheet& s : m_sheets) {
        widest = std::max({widest, s.w / float(s.nx - 1), s.h / float(s.ny - 1)});
        for (int j = 0; j < s.ny; ++j)
            for (int i = 0; i < s.nx; ++i) {
                const int a = s.first + j * s.row + i;
                held.push_back({k.far[a], k.rx[a] - C[0], k.ry[a] - C[1], a});
            }
    }
    std::ranges::sort(held, {}, &Held::far);

    float phase[6];
    for (int i = 0; i < 6; ++i) phase[i] = luck.in(30 + i, -pi, pi);
    const float slantA = luck.in(36, -.9f, .9f), slantB = luck.in(37, -.9f, .9f), bow = luck.in(38, -.24f, .24f), mood = luck.in(39, .75f, 1.3f) * calm;
    const float turnAt = luck.in(40, -pi, pi), hand = luck(41) < .5f ? -1.f : 1.f, loop = (.17f * std::min(w, h) + 60.f) * luck.in(42, .8f, 1.25f);

    const float ends = m_gone;
    auto        taken = [&](float t) {
        const float u = std::clamp((t - m_arrive) / std::max(ends - m_arrive, .05f), 0.f, 1.f);
        return (length + 24.f) * (1.f - std::pow(1.f - u, 1.55f));
    };
    auto grip = [&](float t, float out[3]) {
        const float u = std::min(1.f, t / m_arrive), e = u * u * (2.2f - 1.2f * u), dx = Q[0] - C[0], dy = Q[1] - C[1], b = bow * std::sin(pi * e);
        out[0] = C[0] + dx * e - dy * b;
        out[1] = C[1] + dy * e + dx * b;
        out[2] = 150.f * soft * std::sin(pi * std::min(1.f, e));
        if (trick == Trick::FLOURISH) {
            const float a = turnAt + hand * 2.4f * pi * u, r = loop * std::pow(std::max(0.f, std::sin(pi * u)), 1.3f);
            out[0] += r * std::cos(a);
            out[1] += r * std::sin(a) * .8f;
        }
    };

    constexpr int   steps = 20;
    constexpr float dt = 1.f / float(rate) / float(steps);
    const float     waves = 1.f / (170.f * soft);
    std::vector<float> wind(m_knots, 0.f);
    size_t             done = 0;
    for (int key = 0; key < m_keys; ++key) {
        if (stop.stop_requested()) return;
        store(key);
        m_ready.store(key + 1, std::memory_order_release);
        m_ready.notify_all();
        if (key + 1 == m_keys) break;
        const float t0 = float(key) / float(rate);
        // The air changes slowly: once a key frame is enough for its shape.
        for (const Sheet& s : m_sheets) {
            float across[6][120];
            for (int i = 0; i < s.nx; ++i) {
                const float x = k.rx[s.first + i] * waves, p = x * 1.3f + phase[0] + t0 * 4.5f, q = x * slantA * 2.6f + phase[2] + t0 * 5.5f, r = x * 3.9f + phase[3] - t0 * 5.f;
                across[0][i] = std::sin(p);
                across[1][i] = .55f * std::sin(q); across[2][i] = .55f * std::cos(q);
                across[3][i] = .25f * std::sin(r); across[4][i] = .25f * std::cos(r);
            }
            for (int j = 0; j < s.ny; ++j) {
                const float y = k.ry[s.first + j * s.row] * waves, one = std::cos(y * 1.7f + phase[1] - t0 * 3.5f), two = std::cos(y * 2.6f), three = std::sin(y * 2.6f),
                            four_ = std::cos(y * slantB * 3.9f), five = std::sin(y * slantB * 3.9f);
                float* out = &wind[s.first + j * s.row];
                for (int i = 0; i < s.nx; ++i) out[i] = across[0][i] * one + across[1][i] * two + across[2][i] * three + across[3][i] * four_ - across[4][i] * five;
            }
        }
        for (int step = 0; step < steps; ++step) {
            const float t = t0 + float(step) * dt, limp = smooth(0.f, .10f, t);
            float       pin[3];
            grip(t, pin);
            const float S = std::max(taken(t), 26.f * soft);
            // It slows down once it is there: it should go through the point, not past it and off the screen.
            const float drag = 1.f - (3.2f + 13.f * smooth(m_arrive - .10f, m_arrive + .03f, t)) * dt, a = dt * dt * limp, sway = 120.f * std::sin(t * 6.f + phase[4]) * soft, fall = 330.f * soft, puff = 1700.f * soft * mood;
            const float spin = trick == Trick::TWIRL ? hand * 5200.f * soft * smooth(.05f, .22f, t) : 0.f, wide = 1.f / (.55f * std::hypot(w, h));
            float *     x = k.x.data(), *y = k.y.data(), *z = k.z.data(), *ox = k.ox.data(), *oy = k.oy.data(), *oz = k.oz.data();
            const four   slow = all(drag), rate2 = all(a), sideways = all(sway), down = all(fall), out = all(puff), px = all(pin[0]), py = all(pin[1]), turn = all(spin), away = all(wide);
            for (int i = 0; i < m_knots; i += 4) {
                const four X = load(x + i), Y = load(y + i), Z = load(z + i);
                four       fx = sideways, fy = down;
                if (spin != 0.f) {
                    const four dx = X - px, dy = Y - py, over = overRoot(dx * dx + dy * dy + 900.f), f = turn * over * most(all(0.f), 1.2f - away / over);
                    fx -= dy * f;
                    fy += dx * f;
                }
                const four nx = X + (X - load(ox + i)) * slow + fx * rate2, ny = Y + (Y - load(oy + i)) * slow + fy * rate2,
                           nz = Z + (Z - load(oz + i)) * slow + load(wind.data() + i) * out * rate2;
                keep(ox + i, X); keep(oy + i, Y); keep(oz + i, Z);
                keep(x + i, nx); keep(y + i, ny); keep(z + i, nz);
            }
            const float angle = spin != 0.f ? hand * 9.f * smooth(.05f, 1.f, t) * t : 0.f, ca = std::cos(angle) * .04f, sa = std::sin(angle) * .04f;
            { // many small steps, one pass each: stiffer than fewer steps with more passes
                for (const Sheet& s : m_sheets) tense(x, y, z, s, step & 1);
                int tail = lastCorner;
                for (size_t n = 1; n < m_sheets.size(); ++n) { // corner to corner
                    const Sheet& s = m_sheets[n];
                    const int    head = s.first;
                    for (float* c : {x, y, z}) c[tail] = c[head] = .5f * (c[tail] + c[head]);
                    tail = s.first + (s.ny - 1) * s.row + s.nx - 1;
                }
                // Only the last few rows to go through still touch cloth that shows.
                for (size_t i = done; i < held.size() && held[i].far <= S; ++i) {
                    const Held& h = held[i];
                    x[h.at] = pin[0] + h.u * ca - h.v * sa;
                    y[h.at] = pin[1] + h.u * sa + h.v * ca;
                    z[h.at] = pin[2];
                }
            }
            while (done < held.size() && held[done].far < S - 3.6f * widest) ++done;
            const four low = all(-140.f), high = all(420.f);
            for (int i = 0; i < m_knots; i += 4) keep(z + i, least(most(load(z + i), low), high));
        }
    }
    // From here on, and up to here: what still has to be repainted.
    for (int i = 0; i < m_keys; ++i) {
        m_before[i] = m_reach[i];
        m_onward[m_keys - 1 - i] = m_reach[m_keys - 1 - i];
        if (!i) continue;
        for (int c = 0; c < 4; ++c) {
            m_before[i][c] = c < 2 ? std::min(m_before[i][c], m_before[i - 1][c]) : std::max(m_before[i][c], m_before[i - 1][c]);
            auto &here = m_onward[m_keys - 1 - i][c], after = m_onward[m_keys - i][c];
            here = c < 2 ? std::min(here, after) : std::max(here, after);
        }
    }
}

void SilkCloth::store(int key) {
    const float t = float(key) / float(rate), u = std::clamp((t - m_arrive) / std::max(m_gone - m_arrive, .05f), 0.f, 1.f);
    const float S = (m_length + 24.f) * (1.f - std::pow(1.f - u, 1.55f)), near = smooth(.1f, .3f, t);
    float*      out = &m_frames[size_t(key) * m_knots * 4];
    const float*         was = key ? out - size_t(m_knots) * 4 : nullptr;
    std::array<float, 4> box = {1e9f, 1e9f, -1e9f, -1e9f};
    float                moved = 0.f, count = 0.f;
    for (const Sheet& s : m_sheets)
        for (int n = 0; n < s.nx * s.ny; ++n) {
            const int   i = s.first + n / s.nx * s.row + n % s.nx;
            float*      p = out + size_t(i) * 4;
            p[0] = m_k.x[i]; p[1] = m_k.y[i]; p[2] = m_k.z[i];
            const bool  through = m_k.far[i] < S && t > m_arrive;
            const float d = std::sqrt((p[0] - m_run.to[0]) * (p[0] - m_run.to[0]) + (p[1] - m_run.to[1]) * (p[1] - m_run.to[1]) + p[2] * p[2]);
            p[3] = through ? 1.f : .9f * (1.f - smooth(20.f, 150.f, d)) * near;
            if (through) continue;
            if (was) {
                const float dx = p[0] - was[size_t(i) * 4], dy = p[1] - was[size_t(i) * 4 + 1];
                moved += dx * dx + dy * dy;
                count += 1.f;
            }
            const float k = distance / (distance - p[2]), x = eye[0] + (p[0] - eye[0]) * k, y = eye[1] + (p[1] - eye[1]) * k;
            box = {std::min(box[0], x), std::min(box[1], y), std::max(box[2], x), std::max(box[3], y)};
        }
    if (box[2] < box[0]) box = {m_run.to[0], m_run.to[1], m_run.to[0], m_run.to[1]};
    m_reach[key] = box;
    m_speed[key] = count > 0.f ? 1.25f * std::sqrt(moved / count) * float(rate) : 0.f;
}

void SilkCloth::at(float seconds, std::vector<float>& out) const {
    const int have = m_ready.load(std::memory_order_acquire), values = m_knots * 4;
    out.resize(values);
    if (have < 1) return;
    const float f = std::clamp(seconds * float(rate), 0.f, float(have - 1));
    const int   i = std::min(int(f), have - 1);
    const float u = f - float(i);
    const float *a = &m_frames[size_t(std::max(i - 1, 0)) * values], *b = &m_frames[size_t(i) * values], *c = &m_frames[size_t(std::min(i + 1, have - 1)) * values],
                *d = &m_frames[size_t(std::min(i + 2, have - 1)) * values];
    const float wa = u * (-.5f + u * (1.f - .5f * u)), wb = 1.f + u * u * (-2.5f + 1.5f * u), wc = u * (.5f + u * (2.f - 1.5f * u)), wd = u * u * (-.5f + .5f * u);
    for (int n = 0; n < values; ++n) out[n] = a[n] * wa + b[n] * wb + c[n] * wc + d[n] * wd;
    for (int n = 3; n < values; n += 4) out[n] = b[n] + (c[n] - b[n]) * u;
}

void SilkCloth::reach(float seconds, bool onward, float out[4]) const {
    const int i = std::clamp(int(seconds * float(rate)) + (onward ? 0 : 1), 0, m_keys - 1);
    std::copy_n((onward ? m_onward : m_before)[i].data(), 4, out);
}

float SilkCloth::speed(float seconds) const {
    const int have = m_ready.load(std::memory_order_acquire);
    return have < 1 ? 0.f : m_speed[std::clamp(int(seconds * float(rate)) + 1, 0, have - 1)];
}

// ------------------------------------------------------------------------------------------------ drawing

bool SilkFx::init(std::string& err) {
    m_cloth = buildProgram("silk_cloth.vert", "silk_cloth.frag", err);
    if (!m_cloth) return false;
    m_lay = buildProgram("silk_lay.vert", "silk_lay.frag", err);
    if (!m_lay) return false;
    m_glint = buildProgram("silk_glint.vert", "silk_glint.frag", err);
    if (!m_glint) return false;
    m_dove = buildProgram("silk_dove.vert", "silk_dove.frag", err);
    if (!m_dove) return false;
    GLint most = 0, major = 0, minor = 0;
    glGetIntegerv(GL_MAX_SAMPLES, &most);
    glGetIntegerv(GL_MAJOR_VERSION, &major);
    glGetIntegerv(GL_MINOR_VERSION, &minor);
    m_samples = std::min(most, 4);
    m_masks = major * 10 + minor >= 31; // one moment for each sample: motion blur and smooth edges in one go
    glGenVertexArrays(1, &m_vao);
    return true;
}

void SilkFx::freeCanvas() {
    glDeleteFramebuffers(4, m_fbo);
    glDeleteTextures(3, m_tex);
    glDeleteRenderbuffers(2, m_buf);
    std::fill_n(m_fbo, 4, 0u);
    std::fill_n(m_tex, 3, 0u);
    std::fill_n(m_buf, 2, 0u);
    m_canvas[0] = m_canvas[1] = 0;
}

void SilkFx::rest() {
    m_cloths.clear();
    if (!m_canvas[0]) return;
    freeCanvas();
    glDeleteTextures(1, &m_knots);
    m_knots = 0;
    m_knotSize[0] = m_knotSize[1] = 0;
}

void SilkFx::destroy() {
    rest();
    for (GLuint* p : {&m_cloth, &m_lay, &m_glint, &m_dove}) {
        if (*p) glDeleteProgram(*p);
        *p = 0;
    }
    if (m_vao) glDeleteVertexArrays(1, &m_vao);
    m_vao = 0;
}

std::shared_ptr<SilkCloth> SilkFx::cloth(const SilkRun& run) {
    // The seed is the run. A window that changes size on the way in keeps its cloth.
    for (const auto& c : m_cloths)
        if (c->run().seed == run.seed && c->run().open == run.open && c->run().quiet == run.quiet) return c;
    if (m_cloths.size() >= 10) m_cloths.erase(m_cloths.begin());
    m_cloths.push_back(std::make_shared<SilkCloth>(run));
    m_cloths.back()->start();
    return m_cloths.back();
}

void SilkFx::prepare(Kind k, const FrameInput& in) {
    (void)cloth(silkRun(k, in));
}

bool SilkFx::canvas(int w, int h) {
    if (m_canvas[0] >= w && m_canvas[1] >= h) return true;
    w = std::max((w + 63) & ~63, m_canvas[0]);
    h = std::max((h + 63) & ~63, m_canvas[1]);
    freeCanvas();
    glGenFramebuffers(4, m_fbo);
    glGenTextures(3, m_tex);
    glGenRenderbuffers(2, m_buf);
    glBindRenderbuffer(GL_RENDERBUFFER, m_buf[0]);
    glRenderbufferStorageMultisample(GL_RENDERBUFFER, m_samples, GL_RGBA8, w, h);
    glBindRenderbuffer(GL_RENDERBUFFER, m_buf[1]);
    glRenderbufferStorageMultisample(GL_RENDERBUFFER, m_samples, GL_DEPTH_COMPONENT16, w, h);
    glBindRenderbuffer(GL_RENDERBUFFER, 0);
    glBindFramebuffer(GL_FRAMEBUFFER, m_fbo[0]);
    glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_RENDERBUFFER, m_buf[0]);
    glFramebufferRenderbuffer(GL_FRAMEBUFFER, GL_DEPTH_ATTACHMENT, GL_RENDERBUFFER, m_buf[1]);
    bool ok = glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    glActiveTexture(GL_TEXTURE1);
    for (int i = 0; i < 3; ++i) {
        glBindTexture(GL_TEXTURE_2D, m_tex[i]);
        // The sum is only ever used at half size, and the shadow is soft: an eighth.
        const int part = i == 0 ? 1 : i == 1 ? 2 : 8;
        glTexStorage2D(GL_TEXTURE_2D, 1, GL_RGBA8, std::max(1, w / part), std::max(1, h / part));
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
        glBindFramebuffer(GL_FRAMEBUFFER, m_fbo[i + 1]);
        glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, m_tex[i], 0);
        ok = ok && glCheckFramebufferStatus(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE;
    }
    glActiveTexture(GL_TEXTURE0);
    m_canvas[0] = w;
    m_canvas[1] = h;
    if (!ok) freeCanvas();
    return ok;
}

namespace {

void set(GLuint p, const char* name, float a) { glUniform1f(glGetUniformLocation(p, name), a); }
void set(GLuint p, const char* name, float a, float b) { glUniform2f(glGetUniformLocation(p, name), a, b); }
void set(GLuint p, const char* name, float a, float b, float c) { glUniform3f(glGetUniformLocation(p, name), a, b, c); }
void set(GLuint p, const char* name, float a, float b, float c, float d) { glUniform4f(glGetUniformLocation(p, name), a, b, c, d); }
void seti(GLuint p, const char* name, int a) { glUniform1i(glGetUniformLocation(p, name), a); }

float linear(float c) { return std::pow(std::max(c, 0.f), 2.2f); }

// Shot silk is woven from two dyes: the Deck's first colors one way, its last ones the other.
void dyes(const FrameInput& in, int which, float a[3], float b[3]) {
    const int n = std::clamp(in.paletteN, 2, 8);
    auto      stop = [&](int i, int c) { return linear(in.palette[((i % n) + n) % n][c]); };
    for (int c = 0; c < 3; ++c) {
        a[c] = n > 2 ? .55f * stop(0, c) + .45f * stop(1, c) : stop(0, c);
        b[c] = .92f * (n > 2 ? .5f * stop(n - 1, c) + .5f * stop(n - 2, c) : stop(n - 1, c));
        if (which) { // small scarves: one color each, all the way through the Deck
            const float solid = stop(which, c), *next = which & 1 ? b : a;
            a[c] = .62f * solid + .38f * next[c];
            b[c] = .30f * solid + .45f * b[c];
        }
    }
}

} // namespace

void SilkFx::sheets(const SilkCloth& cloth, const FrameInput& in, float seconds, const float bounds[4]) {
    const SilkRun& run = cloth.run();
    const float    s = std::max(in.scale, .25f), sx = in.box[2] / std::max(run.size[0], 1.f), sy = in.box[3] / std::max(run.size[1], 1.f);
    // How far it moves while the shutter is open says how many moments are worth drawing, and how sharp they need to be.
    constexpr float shutter = .0095f;
    const float     blur = cloth.speed(seconds) * s * shutter * (run.quiet ? .7f : 1.f);
    const bool      still = in.matte || blur < 3.f || !m_masks || m_samples < 4;
    const int       rounds = still || blur < 14.f || in.quality < .75f ? 1 : blur < 46.f ? 2 : 3, moments = still ? 1 : m_samples * rounds;
    const float     detail = in.matte ? .5f : still ? 1.f : blur < 9.f ? .75f : .5f;

    // Every moment's knots, with one more all round so the smooth surface ends exactly on the cloth's edge.
    int columns = 0, rows = 0;
    for (const auto& sheet : cloth.sheets()) {
        columns = std::max(columns, sheet.nx + 2);
        rows += sheet.ny + 2;
    }
    m_upload.resize(size_t(columns) * rows * moments * 4);
    float lo[2] = {1e9f, 1e9f}, hi[2] = {-1e9f, -1e9f};
    for (int m = 0; m < moments; ++m) {
        cloth.at(seconds + (moments > 1 ? shutter * ((float(m) + .5f) / float(moments) - .5f) : 0.f), m_now);
        int row = m * rows;
        for (const auto& sheet : cloth.sheets()) {
            const float* k = m_now.data() + sheet.first * 4;
            auto         line = [&](int j) { return m_upload.data() + (size_t(row + j + 1) * columns) * 4; };
            for (int j = 0; j < sheet.ny; ++j) {
                float* out = line(j);
                std::memcpy(out + 4, k + size_t(j) * sheet.row * 4, size_t(sheet.nx) * 16);
                for (int i = 1; i <= sheet.nx; ++i) {
                    const float* p = out + i * 4;
                    if (p[3] > .995f) continue;
                    const float z = SilkCloth::distance / (SilkCloth::distance - p[2]);
                    for (int c = 0; c < 2; ++c) {
                        const float v = cloth.eye[c] + (p[c] - cloth.eye[c]) * z;
                        lo[c] = std::min(lo[c], v);
                        hi[c] = std::max(hi[c], v);
                    }
                }
                for (int c = 0; c < 4; ++c) {
                    out[c] = 2.f * out[4 + c] - out[8 + c];
                    float* e = out + (sheet.nx + 1) * 4;
                    e[c] = 2.f * e[c - 4] - e[c - 8];
                }
            }
            float *top = line(-1), *bottom = line(sheet.ny);
            for (int c = 0; c < (sheet.nx + 2) * 4; ++c) {
                top[c] = 2.f * line(0)[c] - line(1)[c];
                bottom[c] = 2.f * line(sheet.ny - 1)[c] - line(sheet.ny - 2)[c];
            }
            row += sheet.ny + 2;
        }
    }
    if (hi[0] < lo[0]) return;

    // Only the part of the screen it is on, on whole pixels.
    const float slack = 6.f * s;
    const float x0 = std::max(bounds[0], std::floor(in.box[0] + lo[0] * sx - slack)), y0 = std::max(bounds[1], std::floor(in.box[1] + lo[1] * sy - slack));
    const float x1 = std::min(bounds[0] + bounds[2], std::ceil(in.box[0] + hi[0] * sx + slack)), y1 = std::min(bounds[1] + bounds[3], std::ceil(in.box[1] + hi[1] * sy + slack));
    if (x1 - x0 < 2.f || y1 - y0 < 2.f) return;
    const float region[4] = {std::floor(x0), std::floor(y0), std::ceil(x1) - std::floor(x0), std::ceil(y1) - std::floor(y0)};

    GLint draw = 0, read = 0, view[4], scissor[4];
    glGetIntegerv(GL_SCISSOR_BOX, scissor);
    glGetIntegerv(GL_DRAW_FRAMEBUFFER_BINDING, &draw);
    glGetIntegerv(GL_READ_FRAMEBUFFER_BINDING, &read);
    glGetIntegerv(GL_VIEWPORT, view);
    glDisable(GL_SCISSOR_TEST);
    if (!canvas(int(std::ceil(std::max(region[2], bounds[2]))), int(std::ceil(std::max(region[3], bounds[3]))))) {
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, GLuint(draw));
        glBindFramebuffer(GL_READ_FRAMEBUFFER, GLuint(read));
        return;
    }
    const int vw = std::max(1, int(std::ceil(region[2] * detail))), vh = std::max(1, int(std::ceil(region[3] * detail)));

    glActiveTexture(GL_TEXTURE1);
    if (m_knotSize[0] < columns || m_knotSize[1] < rows * moments) {
        glDeleteTextures(1, &m_knots);
        glGenTextures(1, &m_knots);
        glBindTexture(GL_TEXTURE_2D, m_knots);
        m_knotSize[0] = std::max(m_knotSize[0], columns);
        m_knotSize[1] = std::max(m_knotSize[1], rows * m_samples * 3);
        glTexStorage2D(GL_TEXTURE_2D, 1, GL_RGBA32F, m_knotSize[0], m_knotSize[1]);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_NEAREST);
    } else glBindTexture(GL_TEXTURE_2D, m_knots);
    glTexSubImage2D(GL_TEXTURE_2D, 0, 0, 0, columns, rows * moments, GL_RGBA, GL_FLOAT, m_upload.data());
    glActiveTexture(GL_TEXTURE0);

    setCommonUniforms(m_cloth, in);
    glBindVertexArray(m_vao);
    seti(m_cloth, "uKnots", 1);
    set(m_cloth, "uRegion", region[0], region[1], region[2], region[3]);
    set(m_cloth, "uMap", sx, sy);
    set(m_cloth, "uEye", cloth.eye[0], cloth.eye[1], SilkCloth::distance);
    set(m_cloth, "uSize", run.size[0], run.size[1]);
    set(m_cloth, "uFrom", run.from[0], run.from[1]);
    set(m_cloth, "uTo", run.to[0], run.to[1]);
    set(m_cloth, "uClock", seconds);
    set(m_cloth, "uCalm", run.quiet ? 1.f : 0.f);
    seti(m_cloth, "uMatte", in.matte);
    const float big = std::max(1.f, std::sqrt(run.size[0] * run.size[1]) / 775.f);
    set(m_cloth, "uLight", .5f * run.size[0] + 860.f * big, .5f * run.size[1] - 800.f * big, 760.f * big);
    const GLint grid = glGetUniformLocation(m_cloth, "uGrid"), mesh = glGetUniformLocation(m_cloth, "uMesh");
    const int   fine = still && !in.matte ? 3 : 2;

    for (int round = 0; round < rounds; ++round) {
        glBindFramebuffer(GL_FRAMEBUFFER, m_fbo[0]);
        glViewport(0, 0, vw, vh);
        glEnable(GL_SCISSOR_TEST);
        glScissor(0, 0, vw, vh);
        glClearColor(0, 0, 0, 0);
        glDepthMask(GL_TRUE);
        glClearDepthf(1.f);
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT);
        glEnable(GL_DEPTH_TEST);
        glDepthFunc(GL_LEQUAL);
        glDisable(GL_BLEND);
        glUseProgram(m_cloth);
        const int shots = moments / rounds;
        if (shots > 1) glEnable(GL_SAMPLE_MASK);
        for (int shot = 0; shot < shots; ++shot) {
            if (shots > 1) glSampleMaski(0, 1u << shot);
            // Neighboring moments go to different rounds, so each round covers the whole shutter.
            int row = (shot * rounds + round) * rows;
            for (const auto& sheet : cloth.sheets()) {
                float a[3], b[3];
                dyes(in, sheet.dye, a, b);
                set(m_cloth, "uDyeA", a[0], a[1], a[2]);
                set(m_cloth, "uDyeB", b[0], b[1], b[2]);
                seti(m_cloth, "uPicture", sheet.dye == 0);
                const int qx = (sheet.nx - 1) * fine, qy = (sheet.ny - 1) * fine;
                glUniform4i(grid, sheet.nx, sheet.ny, 1, row + 1);
                glUniform2i(mesh, qx, qy);
                glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 2 * (qx + 1), qy);
                row += sheet.ny + 2;
            }
        }
        glDisable(GL_SAMPLE_MASK);
        glDisable(GL_DEPTH_TEST);
        glDisable(GL_SCISSOR_TEST);
        glBindFramebuffer(GL_DRAW_FRAMEBUFFER, m_fbo[1]);
        glBlitFramebuffer(0, 0, vw, vh, 0, 0, vw, vh, GL_COLOR_BUFFER_BIT, GL_NEAREST);
        constexpr GLenum spent[] = {GL_COLOR_ATTACHMENT0, GL_DEPTH_ATTACHMENT};
        glInvalidateFramebuffer(GL_READ_FRAMEBUFFER, 2, spent);
        if (rounds > 1) {
            glBindFramebuffer(GL_FRAMEBUFFER, m_fbo[2]);
            glViewport(0, 0, vw, vh);
            if (!round) glClear(GL_COLOR_BUFFER_BIT);
            glEnable(GL_BLEND);
            glBlendFunc(GL_ONE, GL_ONE);
            setCommonUniforms(m_lay, in);
            seti(m_lay, "uSilk", 1);
            glActiveTexture(GL_TEXTURE1);
            glBindTexture(GL_TEXTURE_2D, m_tex[0]);
            seti(m_lay, "uJob", 1);
            set(m_lay, "uWeight", 1.f / float(rounds));
            drawRect(m_lay, region);
            glBindTexture(GL_TEXTURE_2D, m_knots);
            glActiveTexture(GL_TEXTURE0);
            glBindVertexArray(m_vao);
        }
    }

    // A small copy for the soft shadow.
    const int from = rounds > 1 ? 2 : 1, tw = std::max(1, vw / 8), th = std::max(1, vh / 8);
    glBindFramebuffer(GL_READ_FRAMEBUFFER, m_fbo[from]);
    glBindFramebuffer(GL_DRAW_FRAMEBUFFER, m_fbo[3]);
    glBlitFramebuffer(0, 0, tw * 8, th * 8, 0, 0, tw, th, GL_COLOR_BUFFER_BIT, GL_LINEAR);

    glBindFramebuffer(GL_DRAW_FRAMEBUFFER, GLuint(draw));
    glBindFramebuffer(GL_READ_FRAMEBUFFER, GLuint(read));
    glViewport(view[0], view[1], view[2], view[3]);
    glScissor(scissor[0], scissor[1], scissor[2], scissor[3]);
    glEnable(GL_SCISSOR_TEST);
    glEnable(GL_BLEND);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    setCommonUniforms(m_lay, in);
    glActiveTexture(GL_TEXTURE1);
    glBindTexture(GL_TEXTURE_2D, m_tex[from - 1]);
    glActiveTexture(GL_TEXTURE2);
    glBindTexture(GL_TEXTURE_2D, m_tex[2]);
    glActiveTexture(GL_TEXTURE0);
    seti(m_lay, "uSilk", 1);
    seti(m_lay, "uSoft", 2);
    seti(m_lay, "uJob", 0);
    set(m_lay, "uRegion", region[0], region[1], region[2], region[3]);
    const float cw = float(m_canvas[0]) / (from == 2 ? 2.f : 1.f), ch = float(m_canvas[1]) / (from == 2 ? 2.f : 1.f);
    set(m_lay, "uUsed", float(vw) / std::floor(cw), float(vh) / std::floor(ch));
    set(m_lay, "uUsedSoft", float(vw) / float(m_canvas[0]), float(vh) / float(m_canvas[1]));
    set(m_lay, "uShade", in.matte ? 0.f : .60f * smooth(0.f, .14f, seconds) * (run.quiet ? .7f : 1.f));
    const float room = 46.f * s, all[4] = {region[0] - room, region[1] - room, region[2] + 2.f * room, region[3] + 2.f * room};
    drawRect(m_lay, all);
}

void SilkFx::draw(Kind k, const FrameInput& in, const float bounds[4], bool sparks) {
    const bool  open = k == Kind::SILK;
    const float p = std::clamp(in.progress, 0.f, 1.f);
    if (open && p >= 1.f) { // the window itself
        edge(in, 1.f, false, bounds);
        return;
    }
    if (!open && p >= 1.f) return;
    const SilkRun run = silkRun(k, in);
    const float   whole = defaultDuration(k) * silkLength(in.seed, open, in.quietSilk), clock = p * whole;
    const float   seconds = open ? std::max(0.f, run.seconds - std::max(0.f, clock - lead)) : clock;
    const auto c = cloth(run);
    if (in.exact) c->wait();
    if (in.matte) { // the frost behind it lands with it, and is there before the silk turns to glass
        if (seconds < .30f && c->finished()) sheets(*c, in, seconds, bounds);
        return;
    }
    // What is around the window (its glow and shadow) goes at once, and comes back as it lands.
    const float around = smooth(.12f, 0.f, seconds);
    if (around > 0.f) edge(in, around, true, bounds);
    if (seconds < c->gone() + .05f) {
        if (open ? c->finished() : c->has(seconds + .02f)) sheets(*c, in, seconds, bounds);
        else if (!open) { // a very busy PC: the last moment there is
            const float latest = std::max(0.f, c->latest());
            if (c->has(0.f)) sheets(*c, in, std::min(seconds, latest), bounds);
            else edge(in, 1.f, false, bounds);
        }
    }
    if (!open && !run.quiet && trickOf(in.seed, open, run.quiet) == Trick::DOVE) dove(in, *c, clock);
    if (!sparks || run.quiet) return;

    // The glint where it comes from or goes to, and its dust.
    setCommonUniforms(m_glint, in);
    glBindVertexArray(m_vao);
    glEnable(GL_BLEND);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    const float sx = in.box[2] / std::max(c->run().size[0], 1.f), sy = in.box[3] / std::max(c->run().size[1], 1.f);
    set(m_glint, "uAt", in.box[0] + c->run().to[0] * sx, in.box[1] + c->run().to[1] * sy);
    set(m_glint, "uSince", open ? clock : clock - c->gone() + .02f);
    set(m_glint, "uLeft", open ? whole : whole - c->gone() + .02f);
    float a[3], b[3];
    dyes(in, 0, a, b);
    set(m_glint, "uDyeA", a[0], a[1], a[2]);
    set(m_glint, "uDyeB", b[0], b[1], b[2]);
    const int dust = int((open ? 46.f : 84.f) * std::clamp(in.quality, .3f, 1.f));
    glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, 1 + dust);
}

void SilkFx::edge(const FrameInput& in, float weight, bool outside, const float bounds[4]) {
    if (weight <= 0.f) return;
    setCommonUniforms(m_lay, in);
    seti(m_lay, "uSilk", 1); // two samplers never share a unit
    seti(m_lay, "uSoft", 2);
    seti(m_lay, "uJob", 2);
    seti(m_lay, "uMatte", in.matte);
    seti(m_lay, "uOutside", outside);
    set(m_lay, "uWeight", weight);
    glEnable(GL_BLEND);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    // Decorations end well inside this; the rest of the canvas is empty anyway.
    const float  room = 64.f * std::max(in.scale, .25f);
    const float  l = std::max(bounds[0], in.box[0] - room), t = std::max(bounds[1], in.box[1] - room);
    const float  r = std::min(bounds[0] + bounds[2], in.box[0] + in.box[2] + room), b = std::min(bounds[1] + bounds[3], in.box[1] + in.box[3] + room);
    const float  rect[4] = {l, t, r - l, b - t};
    if (rect[2] > 0.f && rect[3] > 0.f) drawRect(m_lay, rect);
}

void SilkFx::dove(const FrameInput& in, const SilkCloth& cloth, float clock) {
    const float since = clock - cloth.gone() + .06f;
    if (since <= 0.f) return;
    const float sx = in.box[2] / std::max(cloth.run().size[0], 1.f), sy = in.box[3] / std::max(cloth.run().size[1], 1.f);
    setCommonUniforms(m_dove, in);
    glBindVertexArray(m_vao);
    glEnable(GL_BLEND);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
    set(m_dove, "uAt", in.box[0] + cloth.run().to[0] * sx, in.box[1] + cloth.run().to[1] * sy);
    set(m_dove, "uSince", since);
    float a[3], b[3];
    dyes(in, 0, a, b);
    set(m_dove, "uDyeA", a[0], a[1], a[2]);
    set(m_dove, "uDyeB", b[0], b[1], b[2]);
    glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 26, 5);
}

} // namespace drip
