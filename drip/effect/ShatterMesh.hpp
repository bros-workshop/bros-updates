// Deterministic per-frame glass poses. A capture can jump to any time without
// stepping a simulation or retaining state for closed windows.
//
// Shatter speaks the house Prism language: a white shaft strikes the pointer,
// splits into a short spectral fan, and faceted plates carry the page on their
// faces with dispersive bevels. `FrameInput::force` sets the violence: calm (0)
// lets the plates fall away, punchy (.5) throws most of them off the output and
// some toward the viewer, violent (1) does that harder and spins them faster.
#pragma once

#include "Effects.hpp"
#include "Pass.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <numbers>
#include <string>

namespace drip {
class ShatterMesh {
    struct Point {
        float x, y;
        Point operator+(Point p) const { return {x + p.x, y + p.y}; }
        Point operator-(Point p) const { return {x - p.x, y - p.y}; }
        Point operator*(float n) const { return {x * n, y * n}; }
    };
    enum Flight : int { FALL, OUT, TOWARD };
    struct Plate {
        std::array<Point, 4> corners;
        Point center;
        float area, release, grit, radius;
        int band, j, flight;
    };
    struct Pose {
        std::array<Point, 4> corners;
        std::array<float, 4> translation; // pixel-space x/y/z, opacity
        std::array<float, 4> rotation;    // axis-angle quaternion
        std::array<float, 4> fracture;    // role, depth of sidewalls, grit, distance along release
        std::array<float, 4> smear{};     // screen-space motion (fb px) between blur copies
        float sortDepth;
    };
    struct Frame {
        float w, h, extent, local, scale, force, lens, gravity, screen, duration, pageAlpha;
        float cameraSin, cameraCos;
        Point impact, origin; // impact in window uv, window center in fb px
        int spokes;
        uint32_t seed;
    };

    static constexpr int maxSpokes = 12, bands = 5, maxGhosts = 6, maxGlints = 8;
    static constexpr float nominalDuration = .76f;
    GLuint m_vao = 0, m_buffer = 0, m_light = 0;

    // lowbias32, Chris Wellons (Unlicense), followed by 24-bit float conversion.
    static float random(uint32_t x) {
        x ^= x >> 16;
        x *= 0x7feb352du;
        x ^= x >> 15;
        x *= 0x846ca68bu;
        x ^= x >> 16;
        return static_cast<float>(x >> 8) / 16777216.f;
    }

    static float smooth(float a, float b, float x) {
        const float t = std::clamp((x - a) / (b - a), 0.f, 1.f);
        return t * t * (3.f - 2.f * t);
    }

    // Rings: 0 the impact, 1-3 concentric fractures, 4 the window border.
    static Point joint(int ring, int j, int spokes, uint32_t seed, Point impact) {
        if (ring == 0) return impact;
        j %= spokes;
        const uint32_t key = seed + static_cast<uint32_t>(17 * j);
        float p = 4.f * j / spokes;
        if (ring < bands - 1 || j % (spokes / 4) != 0) {
            const float angle = (random(key) - .5f) * .64f + (random(key + ring) - .5f) * .23f;
            p += angle * 4.f / spokes;
        }
        p -= std::floor(p / 4.f) * 4.f;
        const float f = p - std::floor(p);
        const Point border = p < 1.f ? Point{f,0} : p < 2.f ? Point{1,f} : p < 3.f ? Point{1-f,1} : Point{0,1-f};
        const float grit = random(key + ring + 440u);
        const float radius = ring == 1 ? .08f + .17f * grit : ring == 2 ? .30f + .16f * grit
                           : ring == 3 ? .56f + .20f * grit : 1.f;
        return impact + (border - impact) * radius;
    }

    static float area(const std::array<Point, 4>& corners) {
        float sum = 0.f;
        for (size_t j = 0; j < corners.size(); ++j) {
            const auto p = corners[j], q = corners[(j + 1) % corners.size()];
            sum += p.x * q.y - p.y * q.x;
        }
        return .5f * std::abs(sum);
    }

    static std::array<float, 3> rotate(const std::array<float, 4>& q, std::array<float, 3> p) {
        const std::array<float, 3> t = {2.f * (q[1]*p[2] - q[2]*p[1]), 2.f * (q[2]*p[0] - q[0]*p[2]), 2.f * (q[0]*p[1] - q[1]*p[0])};
        return {p[0] + q[3]*t[0] + q[1]*t[2] - q[2]*t[1],
                p[1] + q[3]*t[1] + q[2]*t[0] - q[0]*t[2],
                p[2] + q[3]*t[2] + q[0]*t[1] - q[1]*t[0]};
    }

    // Screen position (fb px) and perspective divisor of a plate-local point.
    static Point project(const Frame& c, const Pose& pose, Point uv, float& w) {
        const Point center = (pose.corners[0] + pose.corners[1] + pose.corners[2] + pose.corners[3]) * .25f;
        const auto r = rotate(pose.rotation, {(uv.x - center.x) * c.w, (uv.y - center.y) * c.h, 0.f});
        const float x = (center.x - .5f) * c.w + pose.translation[0] + r[0];
        const float y = (center.y - .5f) * c.h + pose.translation[1] + r[1];
        const float z = pose.translation[2] + r[2];
        const float cx = c.cameraCos * x - c.cameraSin * z, cz = c.cameraSin * x + c.cameraCos * z;
        w = std::max(1.f - cz / c.lens, .02f);
        return c.origin + Point{cx, y} * (1.f / w);
    }

    Pose pose(const Frame& c, const std::array<Plate, maxSpokes * bands>& plates, int i, float time) const {
        constexpr float pi = std::numbers::pi_v<float>;
        const Plate& p = plates[i];
        const int band = p.band, j = p.j, spokes = c.spokes;
        const bool dust = band == bands - 1;
        const uint32_t key = c.seed + static_cast<uint32_t>(31 * i);
        const Plate& neighbor = plates[band * spokes + (j ^ 1)];
        const float f = c.force, w = c.w, h = c.h;
        const float age = std::max(time - p.release, 0.f);
        // Pieces first contract inside their original polygons. Keep their shared
        // plane until the cracks have been seen, so even uneven release cannot cross a seam.
        const float hold = .150f - .030f * f;
        const float flightStart = std::max(hold, p.release) + (p.flight == TOWARD ? .06f * random(key + 12) : 0.f);
        const float flightAge = std::max(time - flightStart, 0.f);
        const float travel = flightAge * smooth(0.f, .080f - .035f * f, flightAge);
        const float mass = std::clamp(std::sqrt(p.area * spokes), .20f, .90f);
        const float thrust = (.82f + .47f * random(key + 4)) * (1.f + .9f * f);
        const Point radial{(p.center.x - c.impact.x) * w, (p.center.y - c.impact.y) * h};
        const float radialLength = std::hypot(radial.x, radial.y);
        const float spokeAngle = 2.f * pi * (j + .5f) / spokes;
        const Point unit = radialLength > 1.f ? radial * (1.f / radialLength) : Point{std::cos(spokeAngle), std::sin(spokeAngle)};
        const float depthSign = j % 2 ? 1.f : -1.f;
        const float flight = travel / (1.f + (.90f - mass) * .45f * travel);

        float x = 0.f, y = 0.f, z = 0.f, afterBounce = 0.f, knock = 0.f, opacity = c.pageAlpha;
        if (p.flight == FALL) {
            const Point away{(p.center.x - neighbor.center.x) * w, (p.center.y - neighbor.center.y) * h};
            const float awayLen = std::max(std::hypot(away.x, away.y), 1.f);
            const float pair = random(c.seed + j/2 + 30*band);
            const float freePair = std::max(p.release, neighbor.release);
            const float contactDelay = .034f + .028f * pair;
            const float contact = std::max(0.f, time - std::max(.215f, freePair));
            knock = std::max(0.f, contact - contactDelay);
            // Some adjacent plates glance off each other. The shared impulse
            // sends each one away from its neighbor in proportion to its mass.
            const float approach = std::min(contact, contactDelay) * .041f;
            const float response = pair > .23f ? c.local * (.085f * knock - approach) / mass : 0.f;
            const float split = std::min(c.local * .052f, 24.f * c.scale) * smooth(0.f, .15f, travel);
            const float vx = radial.x * thrust * 1.05f;
            const float vy = radial.y * thrust * .58f - h * (.06f + .12f * p.grit) * (1.f + 1.6f * f);
            x = vx * flight + away.x / awayLen * (response + split);
            const float vz = c.extent * (.25f + .37f * p.grit) * (random(key + 8) > .26f ? -1.f : .74f);
            z = vz * flight + depthSign * response * .68f;

            const float y0 = p.center.y * h;
            const float sill = .98f * h;
            const float gravity = h * 7.2f;
            y = vy * travel + .5f * gravity * travel * travel;
            if (p.grit > .77f && f < .5f && y0 < sill && y0 + y > sill) {
                const float hitSpeed = std::sqrt(vy * vy + 2.f * gravity * (sill - y0));
                const float hitAge = (hitSpeed - vy) / gravity;
                // Test the x and depth at contact, so exiting the sill later
                // never switches a falling shard back to its original path.
                const float hitFlight = hitAge / (1.f + (.90f - mass) * .45f * hitAge);
                const float hitX = (p.center.x - .5f) * w + vx * hitFlight;
                if (std::abs(hitX) < .48f * w && std::abs(vz * hitFlight) < .21f * c.local) {
                    afterBounce = travel - hitAge;
                    y = sill - y0 + afterBounce * (-.38f * hitSpeed + .5f * gravity * afterBounce);
                }
            }
        } else if (p.flight == OUT) {
            // Thrown clear of the output, mostly sideways and up, before gravity bends the arc.
            const float side = unit.x >= 0.f ? 1.f : -1.f;
            Point heading = unit * 1.6f + Point{.25f * side, -.55f - .35f * random(key + 15)};
            heading = heading * (1.f / std::max(std::hypot(heading.x, heading.y), .001f));
            const float speed = c.screen * (.12f + 1.28f * f) * (.78f + .44f * random(key + 13)) * (1.15f - .3f * mass);
            x = heading.x * speed * travel;
            y = heading.y * speed * travel + .5f * c.gravity * travel * travel;
            z = c.extent * (random(key + 14) - .55f) * .9f * travel;
        } else {
            // Toward the viewer: the plate swells in perspective and passes the camera.
            const float vz = c.lens * (.95f + .80f * f) * (.80f + .40f * random(key + 16));
            z = vz * travel + .5f * c.lens * 1.3f * travel * travel;
            const float drift = c.extent * (.10f + .20f * f);
            x = unit.x * drift * travel;
            y = unit.y * drift * travel - .05f * c.extent * travel + .25f * c.gravity * travel * travel * .2f;
            const float near = 1.f - z / c.lens;
            opacity *= smooth(.22f, .45f, near);
        }

        // Slivers spin fastest; every spin rate rises with the force.
        const float spin = (2.55f + 2.15f * random(key + 5)) / (.46f + mass) * (1.f + .8f * f) * (dust ? 1.f + .5f * f : 1.f);
        const float angle = spin * (p.flight == FALL ? flight : travel) + .8f * afterBounce + depthSign * .65f * knock;
        // A front-on blow applies torque about the in-plane lever arm.
        const float direction = std::atan2(unit.y, unit.x) + pi * .5f + (.78f + .9f * f) * (random(key + 6) - .5f);
        const float half = .5f * angle * depthSign;
        const float axisZ = .26f + .18f * f * (random(key + 17) - .5f);
        const float axisXY = std::sqrt(1.f - axisZ * axisZ) * std::sin(half);
        opacity *= dust ? smooth(.005f, .039f, age) : 1.f;
        // Falling glass dissolves late in its fall, each plate at its own moment, so the
        // stream of plates through the lower part of the frame thins out instead of strobing.
        if (p.flight == FALL) {
            // Small pieces go first: their cascade is what crowds the middle of the frame.
            const float fade = (dust ? .10f : .12f + .30f * smooth(.25f, .70f, mass)) + .14f * random(key + 18);
            opacity *= 1.f - smooth(fade, fade + .16f, flightAge);
        }
        // Small pieces get thin walls, so slivers read as glass edges rather than sticks.
        const float wall = std::clamp(.045f * std::sqrt(p.area * w * h), 1.5f * c.scale, 8.f * c.scale);
        const float depth = dust ? 0.f : wall * smooth(.007f, .092f, age);
        const float role = band == 0 ? 0.f : dust ? 3.f : band == bands - 2 ? 2.f : 1.f;
        return {p.corners, {x, y, z, opacity},
                {axisXY * std::cos(direction), axisXY * std::sin(direction), axisZ * std::sin(half), std::cos(half)},
                {role, depth, p.grit, smooth(0.f, .065f, age)}, {},
                c.cameraSin * ((p.center.x - .5f) * w + x) + c.cameraCos * z};
    }

  public:
    void init() {
        glGenVertexArrays(1, &m_vao);
        glGenBuffers(1, &m_buffer);
        glBindVertexArray(m_vao);
        glBindBuffer(GL_ARRAY_BUFFER, m_buffer);
        constexpr std::array<size_t, 6> offsets = {
            offsetof(Pose, corners), offsetof(Pose, corners) + sizeof(Point) * 2,
            offsetof(Pose, translation), offsetof(Pose, rotation), offsetof(Pose, fracture), offsetof(Pose, smear),
        };
        for (GLuint attr = 0; attr < offsets.size(); ++attr) {
            glEnableVertexAttribArray(attr);
            glVertexAttribPointer(attr, 4, GL_FLOAT, GL_FALSE, sizeof(Pose), reinterpret_cast<void*>(offsets[attr]));
            glVertexAttribDivisor(attr, 1);
        }
        glBindVertexArray(0);
        std::string err;
        m_light = burn::buildProgram("shatter_light.vert", "shatter_light.frag", err);
        lightError = err;
    }
    std::string lightError; // empty when the Prism strike and glints are available

    void destroy() {
        glDeleteBuffers(1, &m_buffer);
        glDeleteVertexArrays(1, &m_vao);
        glDeleteProgram(m_light);
        m_buffer = m_vao = m_light = 0;
    }

    void draw(GLuint program, const FrameInput& in, const float bounds[4]) const {
        constexpr float radians = std::numbers::pi_v<float> / 180.f;
        Frame c{};
        const float yaw = in.cameraAngle * radians;
        c.cameraSin = std::sin(yaw);
        c.cameraCos = std::cos(yaw);
        c.w = in.box[2];
        c.h = in.box[3];
        c.scale = in.scale;
        c.force = std::clamp(in.force, 0.f, 1.f);
        c.extent = std::max(c.w, c.h);
        c.local = std::min(c.w, c.h);
        c.lens = 1.46f * c.extent;
        c.origin = {in.box[0] + .5f * c.w, in.box[1] + .5f * c.h};
        const float fbW = std::max(in.fbSize[0], c.w), fbH = std::max(in.fbSize[1], c.h);
        c.screen = std::hypot(fbW, fbH);
        c.gravity = 2.3f * fbH;
        c.impact = {std::clamp(in.impact[0], .008f, .992f), std::clamp(in.impact[1], .008f, .992f)};
        c.duration = in.progress > .001f && in.time > 0.f ? in.time / in.progress : nominalDuration;
        const float elapsed = in.progress * c.duration;
        // Preserve the hit and first fractures at ordinary playback speeds. Fit
        // the same event sequence into unusually short duration overrides.
        constexpr float releasePhase = .24f;
        const float releaseWindow = std::min(releasePhase, .42f * c.duration);
        auto timeline = [&](float t) {
            return t <= releaseWindow ? t * releasePhase / releaseWindow
                : releasePhase + (t - releaseWindow) * (nominalDuration - releasePhase) / (c.duration - releaseWindow);
        };
        const float time = timeline(elapsed);
        const float fadeWindow = std::min(.15f / c.duration, .50f);
        c.pageAlpha = 1.f - smooth(1.f - fadeWindow, 1.f, in.progress);
        c.spokes = in.quality < .7f ? 8 : maxSpokes;
        const int count = c.spokes * bands;
        c.seed = static_cast<uint32_t>(std::clamp(in.seed, 0.f, 1.f) * 65536.f) * 0x9e3779b9u;
        std::array<Plate, maxSpokes * bands> plates{};

        // Shares of the three flights. Inner plates and slivers favor the viewer.
        // Punchy keeps the frame full (25% toward, 30% off-screen); violent empties it (32%, 58%).
        const float towardShare = .32f * std::min(1.f, 1.6f * c.force);
        const float outShare = c.force <= .5f ? .60f * c.force : .30f + .56f * (c.force - .5f);
        for (int i = 0; i < count; ++i) {
            const int band = i / c.spokes, j = i % c.spokes;
            const uint32_t key = c.seed + static_cast<uint32_t>(31 * i);
            auto& p = plates[i];
            p.band = band;
            p.j = j;
            p.grit = random(key + 9);
            if (band < bands - 1)
                p.corners = {joint(band,j,c.spokes,c.seed,c.impact), joint(band+1,j,c.spokes,c.seed,c.impact),
                             joint(band+1,j+1,c.spokes,c.seed,c.impact), joint(band,j+1,c.spokes,c.seed,c.impact)};
            else {
                const Point site = c.impact + (joint(bands-1,j,c.spokes,c.seed,c.impact) - c.impact) * (.14f + .68f * p.grit);
                const Point d{(1.2f + 2.9f * p.grit) * c.scale / c.w, (2.6f + 4.7f * p.grit) * c.scale / c.h};
                p.corners = {site + Point{-d.x,-d.y}, site + Point{d.x,-.12f*d.y}, site + Point{.3f*d.x,d.y}, site + Point{-d.x,-d.y}};
            }
            p.center = (p.corners[0] + p.corners[1] + p.corners[2] + p.corners[3]) * .25f;
            p.area = area(p.corners);
            p.radius = std::hypot((p.center.x - c.impact.x) * c.w, (p.center.y - c.impact.y) * c.h) / std::hypot(c.w, c.h);
            p.release = .041f + .24f * (1.f - .35f * c.force) * p.radius + .018f * random(key + 2);
            const float roll = random(key + 11) * (.55f + .9f * std::min(p.radius * 1.6f, 1.f)) * (band == bands - 1 ? .6f : 1.f);
            p.flight = roll < towardShare ? TOWARD : roll < towardShare + outShare ? OUT : FALL;
        }

        // Motion blur: each fast plate is drawn as up to four sub-frame copies. The newest
        // is drawn first and opaque, older copies over it at 1/2, 1/3, ..., so overlapping
        // copies weigh equally and the trail thins toward its oldest end.
        const float shutter = (1.f / 120.f) * (1.f + .5f * c.force) * nominalDuration / std::max(c.duration, .2f);
        std::array<Pose, maxSpokes * bands * maxGhosts> poses{};
        std::array<int, maxSpokes * bands> order{}, copies{};
        std::array<float, maxSpokes * bands> exposure{};
        std::array<std::array<float, 4>, maxSpokes * bands> moves{}; // trail length, motion x/y, screen area
        float extraArea = 0.f;
        std::array<Pose, maxSpokes * bands> primary{};
        std::array<std::array<float, 4>, maxGlints> glints{};
        int glintCount = 0;
        const std::array<float, 3> light = {-.49f / 0.9184f, -.61f / 0.9184f, .62f / 0.9184f};
        for (int i = 0; i < count; ++i) {
            primary[i] = pose(c, plates, i, time);
            order[i] = i;
            float w0 = 1.f, w1 = 1.f;
            const Point now = project(c, primary[i], plates[i].center, w0);
            const Pose before = pose(c, plates, i, std::max(time - shutter, 0.f));
            const Point then = project(c, before, plates[i].center, w1);
            // Spin moves the corners further than the center; blur for the fastest of them.
            float moved = std::hypot(now.x - then.x, now.y - then.y);
            for (int k = 0; k < 4; ++k) {
                float wa, wb;
                const Point a = project(c, primary[i], plates[i].corners[k], wa), b = project(c, before, plates[i].corners[k], wb);
                moved = std::max(moved, std::hypot(a.x - b.x, a.y - b.y));
            }
            copies[i] = primary[i].translation[3] <= 0.f ? 1 : std::clamp(1 + static_cast<int>(moved / (3.f * c.scale)), 1, w0 < .45f ? 3 : maxGhosts);
            moves[i] = {moved, now.x - then.x, now.y - then.y, plates[i].area * c.w * c.h / (w0 * w0)};
            extraArea += (copies[i] - 1) * moves[i][3];

            // Exit glints: a face swinging through the key light's mirror angle.
            const auto& q = primary[i].rotation;
            const auto n = rotate(q, {0.f, 0.f, 1.f});
            const float facing = n[2];
            const std::array<float, 3> reflected = {2.f * facing * n[0], 2.f * facing * n[1], 2.f * facing * n[2] - 1.f};
            const float spec = reflected[0] * light[0] + reflected[1] * light[1] + reflected[2] * light[2];
            const float flightAge = time - std::max(.150f - .030f * c.force, plates[i].release);
            const float strength = smooth(.955f, .995f, spec) * smooth(.03f, .07f, flightAge) * (1.f - smooth(.42f, .55f, flightAge))
                                 * (plates[i].band == bands - 1 ? .6f : 1.f) * primary[i].translation[3] * (facing > 0.f ? 1.f : 0.f);
            if (strength > .02f && w0 > .3f) {
                // The corner nearest the light, slightly inside the plate.
                Point best{0, 0};
                float bestScore = 1e9f;
                for (int k = 0; k < 4; ++k) {
                    float wk;
                    const Point corner = project(c, primary[i], plates[i].corners[k] * .86f + plates[i].center * .14f, wk);
                    const float score = corner.x + 1.25f * corner.y;
                    if (score < bestScore) bestScore = score, best = corner;
                }
                std::array<float, 4> g = {best.x, best.y, (2.f + 1.4f * plates[i].grit) * c.scale / w0, strength};
                if (glintCount < maxGlints) glints[glintCount++] = g;
                else {
                    auto weakest = std::min_element(glints.begin(), glints.end(), [](auto& a, auto& b) { return a[3] < b[3]; });
                    if ((*weakest)[3] < strength) *weakest = g;
                }
            }
        }
        // Copies cost fill: big plates at full screen size share a budget of about one
        // extra screen of overdraw. The page smear below carries what the copies drop.
        const float budget = 1.1f * fbW * fbH;
        const float thin = extraArea > budget ? budget / extraArea : 1.f;
        for (int i = 0; i < count; ++i) {
            if (thin < 1.f) copies[i] = 1 + static_cast<int>((copies[i] - 1) * thin);
            const float moved = moves[i][0];
            // Never space copies further apart than ~3 px: a fast plate gets a shorter trail,
            // not a stack. Each copy smears the page over its share of the trail, so thin type
            // blurs instead of doubling.
            exposure[i] = shutter * std::min(1.f, (3.f * (copies[i] - 1) + 5.f) * c.scale / std::max(moved, .001f));
            const float share = exposure[i] / shutter / copies[i];
            primary[i].smear = moved > 1.f * c.scale ? std::array<float, 4>{moves[i][1] * share, moves[i][2] * share, 0.f, 0.f}
                                                     : std::array<float, 4>{};
        }
        // Premultiplied snapshots and beveled edges need far-to-near compositing.
        if (time > .041f || yaw != 0.f)
            std::sort(order.begin(), order.begin() + count, [&](int a, int b) { return primary[a].sortDepth < primary[b].sortDepth; });
        int instances = 0;
        for (int n = 0; n < count; ++n) {
            const int i = order[n];
            poses[instances++] = primary[i];
            for (int k = 1; k < copies[i]; ++k) {
                Pose ghost = pose(c, plates, i, std::max(time - exposure[i] * k / copies[i], 0.f));
                ghost.translation[3] *= 1.f / (k + 1);
                ghost.smear = primary[i].smear;
                poses[instances++] = ghost;
            }
        }

        glUniform2f(glGetUniformLocation(program, "uImpact"), c.impact.x, c.impact.y);
        glUniform2f(glGetUniformLocation(program, "uCamera"), c.cameraSin, c.cameraCos);
        glUniform1f(glGetUniformLocation(program, "uFractureProgress"), time / nominalDuration);
        glUniform1f(glGetUniformLocation(program, "uForce"), c.force);
        glBindVertexArray(m_vao);
        glBindBuffer(GL_ARRAY_BUFFER, m_buffer);
        glBufferData(GL_ARRAY_BUFFER, instances * sizeof(Pose), poses.data(), GL_STREAM_DRAW);
        glDrawArraysInstanced(GL_TRIANGLES, 0, 36, instances);

        // The Prism light: the struck shaft with its spectral fan, then the exit glints.
        if (!m_light) return;
        const bool strike = time < .26f;
        if (!strike && glintCount == 0) return;
        burn::setCommonUniforms(m_light, in);
        const Point hit = c.origin + Point{(c.impact.x - .5f) * c.w, (c.impact.y - .5f) * c.h};
        std::array<std::array<float, 4>, maxGlints + 1> rects{};
        int sprites = 0;
        if (strike) {
            // Shaft from the upper left, fan toward the lower right; clipped to the effect bounds.
            const float reach = .62f * std::min(fbW, fbH), fan = .50f * std::hypot(c.w, c.h) + 40.f * c.scale;
            const float l = std::max(bounds[0], hit.x - .84f * reach), t = std::max(bounds[1], hit.y - .56f * reach - 30.f * c.scale);
            const float r = std::min(bounds[0] + bounds[2], hit.x + fan), b = std::min(bounds[1] + bounds[3], hit.y + .85f * fan);
            rects[sprites++] = {l, t, std::max(r - l, 0.f), std::max(b - t, 0.f)};
        }
        for (int g = 0; g < glintCount; ++g) {
            const float s = 9.f * glints[g][2];
            rects[sprites++] = {glints[g][0] - s, glints[g][1] - s, 2.f * s, 2.f * s};
        }
        glUniform4fv(glGetUniformLocation(m_light, "uRects"), maxGlints + 1, rects[0].data());
        glUniform4fv(glGetUniformLocation(m_light, "uGlints"), maxGlints, glints[0].data());
        glUniform4f(glGetUniformLocation(m_light, "uStrike"), hit.x, hit.y, strike ? time : -1.f, c.force);
        glUniform1i(glGetUniformLocation(m_light, "uFirstGlint"), strike ? 1 : 0);
        glBindVertexArray(burn::quadVAO());
        glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 4, sprites);
    }
};
} // namespace drip
