#include "pretend.hpp"

#include <algorithm>
#include <functional>
#include <map>
#include <mutex>
#include <thread>

namespace pretend {
    namespace {
        constexpr double RAD = 3.14159265358979 / 180;

        struct Turn {
            V3 a, b, c; // columns
            V3 operator()(V3 v) const { return a * v.x + b * v.y + c * v.z; }
            V3 back(V3 v) const { return {dot(a, v), dot(b, v), dot(c, v)}; }
        };

        Turn turnOf(const Pose& p) {
            const double cy = std::cos(p.yaw * RAD), sy = std::sin(p.yaw * RAD), cp = std::cos(p.pitch * RAD), sp = std::sin(p.pitch * RAD), cr = std::cos(p.roll * RAD),
                         sr  = std::sin(p.roll * RAD);
            const auto   rot = [&](V3 v) {
                v = {cr * v.x - sr * v.y, sr * v.x + cr * v.y, v.z};
                v = {v.x, cp * v.y - sp * v.z, sp * v.y + cp * v.z};
                return V3{cy * v.x + sy * v.z, v.y, -sy * v.x + cy * v.z};
            };
            return {rot({1, 0, 0}), rot({0, 1, 0}), rot({0, 0, 1})};
        }

        // Joints in the hand's own space: right hand, wrist at the origin, fingers +y, palm +z, one unit is the palm's length.
        std::array<V3, 21> local(const Pose& p) {
            std::array<V3, 21>  j;
            static const V3     knuckle[4] = {{0.25, 0.95, 0.02}, {0.03, 1.0, 0}, {-0.18, 0.94, 0.01}, {-0.36, 0.82, 0.04}};
            static const double bones[4][3] = {{0.46, 0.27, 0.22}, {0.51, 0.31, 0.23}, {0.47, 0.30, 0.23}, {0.36, 0.21, 0.20}};
            static const double lean[4]     = {9, 1, -7, -17};
            for (int f = 0; f < 4; ++f) {
                V3     at    = knuckle[f];
                double total = 0;
                const double curl    = p.curl[f] + ((f ? 14 + 4 * f : 57) - p.curl[f]) * p.pinch * (1 - p.fist); // a pinch bends the index finger to the thumb
                const double bend[3] = {curl * 0.85, curl * 1.15, curl * 0.7};
                j[5 + 4 * f]         = at;
                const double side = lean[f] * p.spread * RAD * (1 - std::min(1.0, curl / 90) * 0.8);
                for (int b = 0; b < 3; ++b) {
                    total += bend[b] * RAD;
                    at = at + V3{std::sin(side) * std::cos(total * 0.5), std::cos(total) * std::cos(side), std::sin(total)} * bones[f][b];
                    j[6 + 4 * f + b] = at;
                }
            }
            j[0]              = {0, 0, 0};
            j[1]              = {0.24, 0.17, 0.08};
            const V3 openTip  = V3{0.24, 0.17, 0.08} + V3{0.33, 0.30, 0.07} + V3{0.20, 0.27, 0.03} + V3{0.12, 0.23, 0.02};
            const V3 openMcp  = {0.24 + 0.30 * (0.6 + 0.4 * p.spread), 0.46, 0.14};
            const V3 fistTip  = mix(j[10], j[6], 0.45) + V3{0, 0.02, 0.17};
            const V3 pinchTip = j[8] + unit(V3{0.20, -0.80, 0.05}) * 0.150;
            V3       tip      = mix(openTip, pinchTip, p.pinch);
            tip               = mix(tip, fistTip, p.fist);
            V3 mcp            = mix(openMcp, p.fist > p.pinch ? V3{0.42, 0.46, 0.30} : V3{0.42, 0.48, 0.40}, std::max(p.pinch, p.fist));
            // Two bones between the knuckle and the tip: put the joint where both lengths fit, bent outward.
            const double l1 = 0.33, l2 = 0.27;
            V3           d = tip - mcp;
            double       n = len(d);
            if (n > l1 + l2 - 0.005) {
                tip = mcp + unit(d) * (l1 + l2 - 0.005);
                d   = tip - mcp;
                n   = len(d);
            }
            const double a   = (l1 * l1 - l2 * l2 + n * n) / (2 * n), h = std::sqrt(std::max(0.0, l1 * l1 - a * a));
            V3           out = V3{1, -0.15, 0.25};
            out              = unit(out - unit(d) * dot(out, unit(d)));
            j[2]             = mcp;
            j[3]             = mcp + unit(d) * a + out * h;
            j[4]             = tip;
            return j;
        }

        struct Round { // a bone: two balls and everything between them
            V3     a, b;
            double ra, rb;
        };
        double cone(V3 p, const Round& r) {
            const V3     ab = r.b - r.a, ap = p - r.a;
            const double t = std::clamp(dot(ap, ab) / dot(ab, ab), 0.0, 1.0);
            return len(ap - ab * t) - (r.ra + (r.rb - r.ra) * t);
        }
        double join(double a, double b, double k) {
            const double h = std::max(k - std::abs(a - b), 0.0) / k;
            return std::min(a, b) - h * h * k * 0.25;
        }
        double egg(V3 p, V3 c, V3 r) {
            const V3     q = p - c, k = {q.x / r.x, q.y / r.y, q.z / r.z};
            const double n = len(k);
            const V3     g = {q.x / (r.x * r.x), q.y / (r.y * r.y), q.z / (r.z * r.z)};
            return n < 1e-9 ? -std::min({r.x, r.y, r.z}) : n * (n - 1) / len(g);
        }

        struct Model {
            std::array<V3, 21> j;
            Turn               turn;
            V3                 origin; // the wrist in camera space
            double             size;
            bool               left;
            V3                 middle;
            double             reach;

            explicit Model(const Pose& p) : j(local(p)), turn(turnOf(p)), size(p.size), left(p.left) {
                const V3 palm = turn({0, 0.55 * size, 0});
                origin        = V3{p.x, p.y, p.z} - palm;
                middle        = {0, 0.75, 0.1};
                reach         = 1.75;
            }
            V3 into(V3 world) const {
                V3 q = turn.back(world - origin) * (1 / size);
                if (left)
                    q.x = -q.x;
                return q;
            }
            V3 out(V3 q) const {
                if (left)
                    q.x = -q.x;
                return origin + turn(q * size);
            }
            double at(V3 q) const {
                V3 arm = q;
                arm.z *= 1.25;
                const double forearm = cone(arm, {{0, 0.02, 0}, {0, -6, -0.4}, 0.205, 0.45});
                const double far     = len(q - middle) - reach;
                if (far > 0.3)
                    return std::min(far, forearm);
                // Palm: a slab of bones, the ball of the thumb and the heel of the hand.
                double d = cone(q, {{0.10, 0.10, 0.0}, j[5] + V3{0, -0.06, 0}, 0.15, 0.125});
                d        = join(d, cone(q, {{0.03, 0.10, 0.0}, j[9] + V3{0, -0.06, 0}, 0.15, 0.125}), 0.10);
                d        = join(d, cone(q, {{-0.06, 0.10, 0.0}, j[13] + V3{0, -0.06, 0}, 0.15, 0.12}), 0.10);
                d        = join(d, cone(q, {{-0.12, 0.10, 0.0}, j[17] + V3{0, -0.05, 0}, 0.14, 0.11}), 0.10);
                d        = join(d, egg(q, {0.21, 0.33, 0.09}, {0.15, 0.27, 0.12}), 0.09);
                d        = join(d, egg(q, {-0.21, 0.32, 0.07}, {0.12, 0.27, 0.10}), 0.09);
                // Forearm, flatter than it is wide.
                d = join(d, forearm, 0.16);
                d = join(d, cone(q, {j[1], j[2], 0.145, 0.12}), 0.10);
                double thumb = join(cone(q, {j[2], j[3], 0.118, 0.100}), cone(q, {j[3], j[4], 0.104, 0.082}), 0.03);
                d            = join(d, thumb, 0.05);
                static const double r[4][4] = {{0.110, 0.097, 0.088, 0.074}, {0.112, 0.099, 0.090, 0.076}, {0.105, 0.093, 0.085, 0.072}, {0.092, 0.080, 0.073, 0.063}};
                for (int f = 0; f < 4; ++f) {
                    const V3* k = &j[5 + 4 * f];
                    double    e = cone(q, {k[0], k[1], r[f][0], r[f][1]});
                    e           = join(e, cone(q, {k[1], k[2], r[f][1], r[f][2]}), 0.02);
                    e           = join(e, cone(q, {k[2], k[3], r[f][2], r[f][3]}), 0.02);
                    // Knuckles and finger pads.
                    e = join(e, len(q - k[1]) - r[f][1] * 1.06, 0.03);
                    d = join(d, e, 0.045);
                }
                return d;
            }
        };

        double hash(int x, int y, unsigned s) {
            uint32_t h = (uint32_t)x * 374761393u + (uint32_t)y * 668265263u + s * 2246822519u;
            h          = (h ^ (h >> 13)) * 1274126177u;
            return ((h ^ (h >> 16)) & 0xffffff) / (double)0xffffff;
        }
        double wave(double x, double y, unsigned s) {
            const int    ix = (int)std::floor(x), iy = (int)std::floor(y);
            const double fx = x - ix, fy = y - iy, u = fx * fx * (3 - 2 * fx), v = fy * fy * (3 - 2 * fy);
            return (hash(ix, iy, s) * (1 - u) + hash(ix + 1, iy, s) * u) * (1 - v) + (hash(ix, iy + 1, s) * (1 - u) + hash(ix + 1, iy + 1, s) * u) * v;
        }

        V3 room(double u, double v, const Look& look) { // u, v in 0..1 from the top left
            const double grain = 0.03 * (wave(u * 40, v * 40, look.seed + 9) - 0.5);
            V3           c;
            if (look.room == 2)
                c = V3{0.10, 0.105, 0.12} * (1.1 - 0.4 * v);
            else {
                c = V3{0.62, 0.60, 0.56} * (0.95 - 0.35 * v + 0.12 * u);
                if (look.room == 1 && u > 0.60 && u < 0.95 && v > 0.06 && v < 0.62) // a window behind
                    c = (std::fabs(u - 0.775) < 0.008 || std::fabs(v - 0.34) < 0.01) ? V3{0.55, 0.55, 0.55} : V3{0.97, 0.98, 1.0};
                if (look.room == 0 || look.room == 3) {
                    // Shelves with books on one side, a door frame on the other.
                    if (u < 0.30 && v > 0.08 && v < 0.80) {
                        const double row = std::fmod((v - 0.08) / 0.18, 1.0);
                        const int    n = (int)((v - 0.08) / 0.18), book = (int)(u * 60);
                        if (row > 0.93)
                            c = {0.36, 0.25, 0.17};
                        else if (row > 0.18 + 0.25 * hash(book, n, look.seed))
                            c = V3{0.25 + 0.6 * hash(book, n, 5), 0.2 + 0.5 * hash(book, n, 6), 0.2 + 0.5 * hash(book, n, 7)} * 0.8;
                        else
                            c = {0.22, 0.19, 0.17};
                    }
                    if (u > 0.86)
                        c = V3{0.74, 0.72, 0.68} * (u > 0.875 ? 0.8 : 0.45);
                }
                if (look.room == 3) {
                    const double q = wave(u * 9, v * 7, look.seed + 3);
                    if (q > 0.62)
                        c = V3{0.8 * wave(u * 5, v * 5, 11), 0.7 * wave(u * 5, v * 5, 12), 0.75 * wave(u * 5, v * 5, 13)};
                    if (q < 0.25) // skin-colored curtain, the unkind case
                        c = {0.78, 0.60, 0.50};
                }
            }
            return c + V3{grain, grain, grain};
        }
    }

    std::array<V3, 21> joints(const Pose& p) {
        const Model        m(p);
        std::array<V3, 21> out;
        for (int i = 0; i < 21; ++i)
            out[i] = m.out(m.j[i]);
        return out;
    }

    std::array<double, 2> onScreen(V3 p, int w, int h, const Look& look) {
        const double f = 0.5 / std::tan(look.fov * RAD / 2);
        return {0.5 + f * p.x / -p.z, 0.5 - f * p.y / -p.z * w / h};
    }

    Picture draw(const Pose& pose, const Look& look, int w, int h, const Pose* second, const Pose* before) {
        Picture              out{w, h, std::vector<uint8_t>((size_t)w * h * 3)};
        std::vector<Model>   hands;
        if (pose.shown)
            hands.emplace_back(pose);
        if (second && second->shown)
            hands.emplace_back(*second);
        const double f     = 0.5 / std::tan(look.fov * RAD / 2);
        const V3     sun   = unit({look.light[0], look.light[1], look.light[2]});
        const V3     tone  = {look.skin[0], look.skin[1], look.skin[2]};
        const V3     mugAt = {pose.x + 0.005, pose.y - 0.012, pose.z + 0.045};

        // Everything but the hands stands still, so it is drawn once per look and kept.
        static std::mutex                                  guard;
        static std::map<std::string, std::vector<float>>   stills;
        const Look&                                        l = look;
        const std::string key = std::to_string(w) + "x" + std::to_string(h) + "," + std::to_string(l.room) + "," + std::to_string(l.person) + "," + std::to_string(l.seed) + "," +
                                std::to_string(l.skin[0]) + "," + std::to_string(l.skin[1]) + "," + std::to_string(l.bright) + "," + std::to_string(l.light[0]) + "," + std::to_string(l.fov);
        const auto shade = [&](const std::vector<Model>& models, double px, double py, const float* still) {
            const V3 ray = unit({(px / w - 0.5) / f, (0.5 - py / h) / f * h / w, -1});
            if (still) {
                bool near = look.mug;
                for (const auto& m : models) {
                    // Near the hand, or near the forearm below it?
                    const V3     c = m.out({0, 0.75, 0.1});
                    const double along = dot(c, ray);
                    near |= len(c - ray * along) < 1.55 * m.size;
                    const V3     a = m.origin, b = m.out({0, -6, -0.4}) - m.origin, x = cross(ray, unit(b));
                    const double gap = std::fabs(dot(a, x)) / std::max(len(x), 1e-6);
                    const V3     q = cross(b, x);
                    const double t = dot(a, q) / std::min(-1e-12, dot(ray, q)), s = dot(ray * t - a, b) / dot(b, b);
                    near |= gap < 0.62 * m.size && s > -0.05 && s < 1.1;
                    near |= std::fabs(dot(ray, q)) < 1e-9;
                }
                if (!near)
                    return V3{still[0], still[1], still[2]};
            }
            struct Hit {
                int    what = 0;
                double d    = 1e9;
            };
            const auto field = [&](V3 p) {
                Hit hit;
                for (size_t i = 0; i < models.size(); ++i) {
                    const double d = models[i].at(models[i].into(p)) * models[i].size;
                    if (d < hit.d)
                        hit = {(int)i + 1, d};
                }
                if (look.mug) {
                    const V3     q = p - mugAt;
                    const double r = std::hypot(q.x, q.z) - 0.040, y = std::fabs(q.y) - 0.048;
                    const double d = std::min(std::max(r, y), 0.0) + std::hypot(std::max(r, 0.0), std::max(y, 0.0)) - 0.002;
                    if (d < hit.d)
                        hit = {10, d};
                }
                if (look.person) {
                    double d = egg(p, {0.02, 0.05, -0.86}, {0.078, 0.108, 0.095});
                    d        = join(d, cone(p, {{0.02, -0.03, -0.88}, {0.02, -0.16, -0.90}, 0.055, 0.06}), 0.03);
                    d        = join(d, egg(p, {0.02, 0.035, -0.765}, {0.014, 0.022, 0.018}), 0.012);
                    if (d < hit.d)
                        hit = {11, d};
                    d = egg(p, {0.02, 0.095, -0.885}, {0.086, 0.085, 0.10});
                    if (d < hit.d)
                        hit = {12, d};
                    d = cone(p, {{-0.13, -0.27, -0.90}, {0.17, -0.27, -0.90}, 0.10, 0.10});
                    d = join(d, cone(p, {{0.02, -0.30, -0.90}, {0.02, -0.7, -0.90}, 0.16, 0.2}), 0.08);
                    if (d < hit.d)
                        hit = {13, d};
                }
                return hit;
            };
            double t = 0.15;
            Hit    hit;
            for (int i = 0; i < 90 && t < 1.4; ++i) {
                hit = field(ray * t);
                if (hit.d < 0.0004)
                    break;
                t += hit.d * 0.9;
            }
            V3 color;
            if (hit.d >= 0.002 || t >= 1.4)
                color = room(px / w, py / h, look);
            else {
                const V3     p = ray * t;
                const double e = 0.0006;
                const V3     a{1, -1, -1}, b{-1, -1, 1}, c{-1, 1, -1}, g{1, 1, 1};
                const V3     n = unit(a * field(p + a * e).d + b * field(p + b * e).d + c * field(p + c * e).d + g * field(p + g * e).d);
                V3           base = tone;
                if (hit.what <= 2) {
                    const Model& m = models[hit.what - 1];
                    const V3     q = m.into(p);
                    V3           ln = m.turn.back(n);
                    const double palm = std::clamp(ln.z * 1.4 + 0.3, 0.0, 1.0); // the inside of a hand is lighter and pinker
                    const double fair = std::min(1.0, 0.35 + dot(tone, {0.33, 0.33, 0.33}));
                    base              = mix(tone, V3{0.5 + 0.38 * fair, 0.33 + 0.33 * fair, 0.27 + 0.29 * fair}, 0.55 * palm);
                    double near = 1e9;
                    int    tipOf = -1;
                    for (int k : {4, 8, 12, 16, 20})
                        if (const double d = len(q - m.j[k]); d < near) {
                            near  = d;
                            tipOf = k;
                        }
                    base = mix(base, V3{base.x * 1.04, base.y * 0.86, base.z * 0.85}, std::exp(-near * near / 0.02) * 0.8);
                    if (palm > 0.5) {
                        double crease = 0;
                        for (int fi = 0; fi < 5; ++fi)
                            for (int k = fi ? 0 : 1; k < 3; ++k) {
                                const int  at = 1 + 4 * fi + k;
                                const V3   along = unit(m.j[at + 1] - m.j[std::max(at - 1, 0)]);
                                const V3   d = q - m.j[at];
                                if (len(d) < 0.16)
                                    crease = std::max(crease, std::exp(-std::pow(dot(d, along) / 0.010, 2)) * 0.45);
                            }
                        const auto line = [&](double cx, double cy, double r, double lo, double hi) {
                            const double ang = std::atan2(q.y - cy, q.x - cx) / RAD;
                            if (ang > lo && ang < hi)
                                crease = std::max(crease, 0.42 * std::exp(-std::pow((std::hypot(q.x - cx, q.y - cy) - r) / 0.011, 2)));
                        };
                        if (q.y < 1.0 && q.y > 0) {
                            line(0.46, 0.22, 0.40, 95, 190);  // around the ball of the thumb
                            line(-0.10, 1.32, 0.66, 235, 292);
                            line(-0.10, 1.32, 0.66, -125, -68);
                            line(0.02, 1.12, 0.40, -140, -50);
                        }
                        base = base * (1 - crease);
                    } else if (tipOf > 0 && near < 0.105) {
                        const V3     along = unit(m.j[tipOf] - m.j[tipOf - 1]);
                        const V3     d = q - m.j[tipOf];
                        const double s = dot(d, along);
                        if (s > -0.07 && s < 0.05 && len(d - along * s) > 0.045 && ln.z < -0.5)
                            base = mix(base, {0.95, 0.80, 0.76}, 0.6);
                    }
                    const double blot = wave(q.x * 14, q.y * 14, 3) - 0.5;
                    base              = base * (1 + 0.07 * blot);
                    if (q.y < -0.35 && !look.mug)
                        base = mix(base, {0.20, 0.24, 0.33}, 1); // sleeve
                } else if (hit.what == 10)
                    base = {0.86, 0.87, 0.90};
                else if (hit.what == 11) {
                    const V3 q = p - V3{0.02, 0.05, -0.76};
                    for (double s : {-1.0, 1.0}) {
                        const double ex = q.x - s * 0.030, ey = q.y - 0.018;
                        if (std::hypot(ex, ey * 1.9) < 0.013)
                            base = std::hypot(ex, ey) < 0.0055 ? V3{0.10, 0.08, 0.07} : V3{0.88, 0.86, 0.84};
                        if (std::fabs(ey - 0.017 + 4 * ex * ex) < 0.003 && std::fabs(ex) < 0.018)
                            base = {0.18, 0.13, 0.10};
                    }
                    if (std::fabs(q.y + 0.050 - 3 * q.x * q.x) < 0.005 && std::fabs(q.x) < 0.026)
                        base = {0.66, 0.34, 0.32};
                } else if (hit.what == 12)
                    base = {0.13, 0.09, 0.07};
                else
                    base = V3{0.20, 0.24, 0.33} * (0.9 + 0.2 * wave(p.x * 90, p.y * 90, 4));
                double open = 1;
                for (int i = 1; i <= 4; ++i) {
                    const double s = 0.006 * i;
                    open -= std::max(0.0, s - field(p + n * s).d) * 28 / i;
                }
                open = std::clamp(open, 0.25, 1.0);
                double lit = 1;
                for (double s = 0.008, k = 0; k < 14 && s < 0.18; ++k) {
                    const double d = field(p + sun * s).d;
                    lit            = std::min(lit, 9 * d / s);
                    s += std::max(0.005, d);
                }
                lit                = std::clamp(lit, 0.0, 1.0);
                const double front = std::clamp(dot(n, sun) * 0.75 + 0.25, 0.0, 1.0);
                const V3     key   = {1.0, 0.96, 0.90}, sky = {0.52, 0.56, 0.62};
                const V3     soft  = {1.0 * (0.25 + 0.75 * lit), 0.86 * (0.18 + 0.82 * lit) + 0.14 * lit, 0.8 * (0.16 + 0.84 * lit) + 0.2 * lit}; // light bleeds red through skin
                const V3     sum   = {key.x * front * soft.x * 0.85 + sky.x * open * 0.62, key.y * front * soft.y * 0.85 + sky.y * open * 0.62, key.z * front * soft.z * 0.85 + sky.z * open * 0.62};
                const double shine = std::pow(std::max(0.0, dot(unit(sun - ray), n)), 22) * 0.10 * lit;
                color              = V3{base.x * sum.x + shine, base.y * sum.y + shine, base.z * sum.z + shine};
            }
            return color * look.bright;
        };

        std::vector<float>* still;
        {
            std::lock_guard lock(guard);
            still = &stills[key];
            if (still->empty()) {
                still->resize((size_t)w * h * 3);
                const auto part = [&](int from) {
                    for (int y = from; y < h; y += 2)
                        for (int x = 0; x < w; ++x) {
                            const V3 c = shade({}, x + 0.5, y + 0.5, nullptr);
                            float*   o = &(*still)[(size_t)(y * w + x) * 3];
                            o[0]       = (float)c.x;
                            o[1]       = (float)c.y;
                            o[2]       = (float)c.z;
                        }
                };
                std::thread other(part, 1);
                part(0);
                other.join();
            }
        }
        const auto every = [&](const std::function<void(int, int)>& pixel) {
            std::vector<std::thread> crew;
            const int                n = std::max(1, look.threads);
            for (int i = 0; i < n; ++i)
                crew.emplace_back([&, i] {
                    for (int y = i; y < h; y += n)
                        for (int x = 0; x < w; ++x)
                            pixel(x, y);
                });
            for (auto& t : crew)
                t.join();
        };
        const auto      back = [&](size_t i) { return V3{(*still)[3 * i], (*still)[3 * i + 1], (*still)[3 * i + 2]}; };
        std::vector<V3> sharp((size_t)w * h);
        every([&](int x, int y) { sharp[(size_t)y * w + x] = shade(hands, x + 0.5, y + 0.5, &(*still)[(size_t)(y * w + x) * 3]); });
        // While the shutter is open the hand slides over what is behind it.
        double dx = 0, dy = 0;
        if (before && look.blur > 0) {
            const auto   now = onScreen({pose.x, pose.y, pose.z}, w, h, look), then = onScreen({before->x, before->y, before->z}, w, h, look);
            const double open = std::min(1.0, look.blur * 30);
            dx                = (then[0] - now[0]) * w * open;
            dy                = (then[1] - now[1]) * h * open;
        }
        const int steps = 1 + (int)std::min(60.0, std::ceil(std::hypot(dx, dy)));
        every([&](int x, int y) {
            V3 c;
            for (int s = 0; s < steps; ++s) {
                const int  u = std::clamp((int)std::lround(x - dx * s / steps), 0, w - 1), v = std::clamp((int)std::lround(y - dy * s / steps), 0, h - 1);
                const auto i = (size_t)v * w + u;
                const V3   b = back(i), d = sharp[i] - b;
                c            = c + (dot(d, d) > 1e-6 ? sharp[i] : back((size_t)y * w + x));
            }
            c = c * (1.0 / steps);
            // Noise grows as the room gets darker, the way a small sensor's does.
            const double loud = look.noise * (0.6 + 0.6 / std::sqrt(look.bright)) * 1.7;
            const auto   g    = [&](int k) { return loud * (hash(x + 977 * k, y, look.seed * 31 + 7) + hash(x, y + 1999 * k, look.seed * 17 + 3) + hash(x + k, y, look.seed) - 1.5); };
            const double v[3] = {c.x + g(1), c.y + g(2), c.z + g(3)};
            for (int k = 0; k < 3; ++k)
                out.rgb[(size_t)(y * w + x) * 3 + k] = (uint8_t)std::clamp(std::pow(std::clamp(v[k], 0.0, 1.0), 0.88) * 255 + 0.5, 0.0, 255.0);
        });
        return out;
    }
}
