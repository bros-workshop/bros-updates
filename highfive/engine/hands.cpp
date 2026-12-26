#include "hands.hpp"

#include <algorithm>
#include <cmath>
#include <utility>
#include <cstdint>

namespace highfive {
    namespace {
        constexpr float PI = 3.14159265f;

        // BT.601, what webcams send, times `scale`.
        inline void tint(float y, float u, float v, float scale, float* to) {
            const float l = 1.164383f * (y - 16), cb = u - 128, cr = v - 128, top = 255 * scale;
            to[0]         = std::clamp((l + 1.596027f * cr) * scale, 0.f, top);
            to[1]         = std::clamp((l - 0.391762f * cb - 0.812968f * cr) * scale, 0.f, top);
            to[2]         = std::clamp((l + 2.017232f * cb) * scale, 0.f, top);
        }
        inline void color(int y, int u, int v, float* to) {
            tint(y, u, v, 1, to);
        }
        inline void pixel(const Frame& f, int x, int y, float* to) {
            const uint8_t* row = f.data + (size_t)y * f.stride;
            if (f.kind == Frame::RGB) {
                to[0] = row[3 * x];
                to[1] = row[3 * x + 1];
                to[2] = row[3 * x + 2];
            } else if (f.kind == Frame::YUYV)
                color(row[2 * x], row[(x & ~1) * 2 + 1], row[(x & ~1) * 2 + 3], to);
            else {
                const uint8_t* uv = f.data + (size_t)f.stride * f.h + (size_t)(y / 2) * f.stride + (x & ~1);
                color(row[x], uv[0], uv[1], to);
            }
        }

        constexpr float FOUND = 0.5f, FOLLOWED = 0.3f; // how sure the model has to be of a new hand, and of one that is followed
        constexpr float SURE = 0.8f;                   // below this it is worth a second look
        constexpr int   MISSES = 3;                    // pictures in a row without it, and the hand is gone

        // The whole picture, shrunk to fit a square with black around it. Every pixel counts, so a noisy sensor averages out.
        void shrink(const Frame& f, int n, float* to, Crew& crew) {
            const float scale = (float)std::max(f.w, f.h) / n;
            const float left = (n - f.w / scale) / 2, top = (n - f.h / scale) / 2;
            crew.run(6, [&](int part) {
                for (int y = n * part / 6; y < n * (part + 1) / 6; ++y)
                    for (int x = 0; x < n; ++x) {
                        float*    out = to + ((size_t)y * n + x) * 3;
                        const int x0 = (int)std::lround((x - left) * scale), x1 = (int)std::lround((x + 1 - left) * scale);
                        const int y0 = (int)std::lround((y - top) * scale), y1 = (int)std::lround((y + 1 - top) * scale);
                        out[0] = out[1] = out[2] = 0;
                        if (x0 < 0 || y0 < 0 || x1 > f.w || y1 > f.h)
                            continue;
                        float sum[3]{}, p[3];
                        int   count = 0;
                        for (int v = y0; v < std::max(y1, y0 + 1) && v < f.h; ++v)
                            for (int u = x0; u < std::max(x1, x0 + 1) && u < f.w; ++u, ++count) {
                                pixel(f, u, v, p);
                                for (int k = 0; k < 3; ++k)
                                    sum[k] += p[k];
                            }
                        for (int k = 0; k < 3; ++k)
                            out[k] = count ? sum[k] / (255 * count) : 0;
                    }
            });
        }

        float straight(float angle) { // to -180..180 degrees
            return angle - 2 * PI * std::floor((angle + PI) / (2 * PI));
        }
    }

    bool tipsInside(const Hand& hand, int w, int h) {
        const auto in = [&](const Mark& m) { return m.x > 0.01f * w && m.x < 0.99f * w && m.y > 0.01f * h && m.y < 0.99f * h; };
        return in(hand.at[8]) && in(hand.at[3]); // the thumb's last joint: its tip may swing out as it opens
    }

    std::unique_ptr<Tracker> Tracker::open(const std::string& where, int threads, std::string& why) {
        std::unique_ptr<Tracker> t(new Tracker(threads));
        t->m_palm  = Net::load(where + "/palm.net", t->m_crew, why);
        t->m_marks = t->m_palm ? Net::load(where + "/marks.net", t->m_crew, why) : nullptr;
        if (!t->m_marks)
            return nullptr;
        if (t->m_palm->outputCount() != 4 || t->m_palm->inputSize() != 192 || t->m_marks->outputCount() != 4 || t->m_marks->outputSize(0) != 63) {
            why = where + ": these networks are not the ones this program was built for";
            return nullptr;
        }
        if (!t->m_palm->share(*t->m_marks) || !t->m_marks->hold()) {
            why = "High Five could not keep what it sees out of swap.";
            return nullptr;
        }
        return t;
    }

    Tracker::~Tracker() {
        if (m_marks)
            wipe();
    }

    std::optional<Hand> Tracker::look(const Frame& f) {
        // A followed hand is looked for where it is going. When that picture says little, because the hand is a blur or because
        // this is not the hand at all, the whole picture is searched too, and the surer of the two counts.
        const auto          was = m_box;
        std::optional<Hand> hand;
        if (was) {
            hand = read(f, {was->x + m_dx, was->y + m_dy, was->size, was->turn});
            if (hand)
                m_dx = m_box->x - was->x, m_dy = m_box->y - was->y;
        }
        if (!hand || hand->sure < SURE) {
            const auto followed = m_box;
            if (const auto box = search(f)) {
                auto found = read(f, *box);
                if (found && found->sure > std::max(FOUND, hand ? hand->sure : 0)) {
                    if (was)
                        m_dx = m_box->x - was->x, m_dy = m_box->y - was->y;
                    found->fresh = !was;
                    hand         = found;
                } else
                    m_box = followed;
            }
        }
        m_missed = hand && hand->sure >= FOUND ? 0 : m_missed + 1;
        if (m_missed > MISSES)
            forget();
        return m_box ? hand : std::nullopt;
    }

    std::optional<Tracker::Box> Tracker::search(const Frame& f) {
        const int n = m_palm->inputSize();
        shrink(f, n, m_palm->input(), m_crew);
        m_palm->run();
        struct Found {
            float score, x0, y0, x1, y1, wristX, wristY, middleX, middleY;
        };
        std::vector<Found> all;
        const auto         scan = [&](const float* boxes, const float* scores, int cells, int each) {
            for (int i = 0; i < cells * cells * each; ++i) {
                const float score = 1 / (1 + std::exp(-std::clamp(scores[i], -100.f, 100.f)));
                if (score < 0.5f)
                    continue;
                const float* b = boxes + 18 * i;
                const int    cell = i / each;
                const float  ax = (cell % cells + 0.5f) / cells * n, ay = (cell / cells + 0.5f) / cells * n;
                const float  x = b[0] + ax, y = b[1] + ay;
                all.push_back({score, x - b[2] / 2, y - b[3] / 2, x + b[2] / 2, y + b[3] / 2, b[4] + ax, b[5] + ay, b[8] + ax, b[9] + ay});
            }
        };
        scan(m_palm->output(0), m_palm->output(2), 24, 2);
        scan(m_palm->output(1), m_palm->output(3), 12, 6);
        if (all.empty())
            return {};
        std::ranges::sort(all, [](const Found& a, const Found& b) { return a.score > b.score; });
        const auto overlap = [](const Found& a, const Found& b) {
            const float w = std::min(a.x1, b.x1) - std::max(a.x0, b.x0), h = std::min(a.y1, b.y1) - std::max(a.y0, b.y0);
            const float both = std::max(w, 0.f) * std::max(h, 0.f);
            return both / ((a.x1 - a.x0) * (a.y1 - a.y0) + (b.x1 - b.x0) * (b.y1 - b.y0) - both);
        };
        // Overlapping finds are one hand: average them by score. Of several hands, take the largest, which is the nearest.
        std::vector<bool>  used(all.size());
        Found              best{};
        float              bestSize = 0;
        for (size_t i = 0; i < all.size(); ++i) {
            if (used[i])
                continue;
            Found       sum{};
            float       weight = 0;
            const Found lead   = all[i];
            for (size_t j = i; j < all.size(); ++j)
                if (!used[j] && (j == i || overlap(lead, all[j]) > 0.3f)) {
                    used[j] = true;
                    weight += all[j].score;
                    for (float Found::*m : {&Found::x0, &Found::y0, &Found::x1, &Found::y1, &Found::wristX, &Found::wristY, &Found::middleX, &Found::middleY})
                        sum.*m += all[j].*m * all[j].score;
                }
            for (float Found::*m : {&Found::x0, &Found::y0, &Found::x1, &Found::y1, &Found::wristX, &Found::wristY, &Found::middleX, &Found::middleY})
                sum.*m /= weight;
            const float size = std::max(sum.x1 - sum.x0, sum.y1 - sum.y0);
            if (size > bestSize) {
                best     = sum;
                bestSize = size;
            }
        }
        const float scale = (float)std::max(f.w, f.h) / n, left = (n - f.w / scale) / 2, top = (n - f.h / scale) / 2;
        const float turn = straight(PI / 2 - std::atan2(best.wristY - best.middleY, best.middleX - best.wristX));
        // From the palm to the whole hand: 2.6 times the size, moved half a palm toward the fingers.
        const float up = 0.5f * (best.y1 - best.y0);
        return Box{((best.x0 + best.x1) / 2 + up * std::sin(turn) - left) * scale, ((best.y0 + best.y1) / 2 - up * std::cos(turn) - top) * scale, 2.6f * bestSize * scale, turn};
    }

    std::optional<Hand> Tracker::read(const Frame& f, const Box& box) {
        const int   n = m_marks->inputSize();
        const float c = std::cos(box.turn), s = std::sin(box.turn), step = box.size / n;
        float*      in = m_marks->input();
        m_crew.run(6, [&](int part) {
            float p[4][3];
            for (int y = n * part / 6; y < n * (part + 1) / 6; ++y)
                for (int x = 0; x < n; ++x) {
                    const float u = (x + 0.5f - n / 2.f) * step, v = (y + 0.5f - n / 2.f) * step;
                    const float fx = box.x + c * u - s * v - 0.5f, fy = box.y + s * u + c * v - 0.5f;
                    float*      out = in + ((size_t)y * n + x) * 3;
                    if (!(fx >= 0 && fy >= 0 && fx < f.w - 1 && fy < f.h - 1)) {
                        out[0] = out[1] = out[2] = 0;
                        continue;
                    }
                    const int   x0 = (int)fx, y0 = (int)fy;
                    const float dx = fx - x0, dy = fy - y0, a = (1 - dx) * (1 - dy), b = dx * (1 - dy), d = (1 - dx) * dy, e = dx * dy;
                    if (f.kind == Frame::YUYV) {
                        // Brightness is blended between four pixels, color taken from the nearest pair: half as fine to begin with.
                        const uint8_t *r0 = f.data + (size_t)y0 * f.stride, *r1 = r0 + f.stride, *near = dy < 0.5f ? r0 : r1;
                        const int      pair = (dx < 0.5f ? x0 : x0 + 1) & ~1;
                        tint(a * r0[2 * x0] + b * r0[2 * x0 + 2] + d * r1[2 * x0] + e * r1[2 * x0 + 2], near[2 * pair + 1], near[2 * pair + 3], 1 / 255.f, out);
                        continue;
                    }
                    pixel(f, x0, y0, p[0]);
                    pixel(f, x0 + 1, y0, p[1]);
                    pixel(f, x0, y0 + 1, p[2]);
                    pixel(f, x0 + 1, y0 + 1, p[3]);
                    for (int k = 0; k < 3; ++k)
                        out[k] = (p[0][k] * a + p[1][k] * b + p[2][k] * d + p[3][k] * e) / 255;
                }
        });
        m_marks->run();
        Hand hand{};
        hand.sure = m_marks->output(1)[0];
        if (!(hand.sure >= FOLLOWED))
            return {};
        hand.right         = m_marks->output(2)[0];
        const float* marks = m_marks->output(0);
        const float* bones = m_marks->output(3);
        for (int i = 0; i < 21; ++i) {
            const float u = (marks[3 * i] - n / 2.f) * step, v = (marks[3 * i + 1] - n / 2.f) * step;
            hand.at[i]    = {box.x + c * u - s * v, box.y + s * u + c * v, marks[3 * i + 2] * step};
            hand.bones[i] = {c * bones[3 * i] - s * bones[3 * i + 1], s * bones[3 * i] + c * bones[3 * i + 1], bones[3 * i + 2]};
        }
        float px = 0, py = 0;
        for (int i : {0, 5, 9, 13, 17}) {
            px += hand.at[i].x / 5;
            py += hand.at[i].y / 5;
        }
        hand.edge = std::min({px, f.w - px, py, f.h - py});
        hand.tips = tipsInside(hand, f.w, f.h);
        // Where to cut next time: upright along the hand, around the wrist and the knuckles, twice their size.
        const auto& a    = hand.at;
        const float mx = ((a[5].x + a[13].x) / 2 + a[9].x) / 2, my = ((a[5].y + a[13].y) / 2 + a[9].y) / 2;
        const float turn = straight(PI / 2 - std::atan2(a[0].y - my, mx - a[0].x));
        const float tc = std::cos(turn), ts = std::sin(turn);
        float       lx = 1e9f, hx = -1e9f, ly = 1e9f, hy = -1e9f;
        for (int i : {0, 1, 2, 3, 5, 6, 9, 10, 13, 14, 17, 18}) {
            const float x = tc * a[i].x + ts * a[i].y, y = -ts * a[i].x + tc * a[i].y;
            lx = std::min(lx, x);
            hx = std::max(hx, x);
            ly = std::min(ly, y);
            hy = std::max(hy, y);
        }
        const float x = (lx + hx) / 2, y = (ly + hy) / 2 - 0.1f * (hy - ly);
        m_box = Box{tc * x - ts * y, ts * x + tc * y, 2 * std::max(hx - lx, hy - ly), turn};
        if (!(m_box->size > 24) || !std::isfinite(m_box->x) || !std::isfinite(m_box->y))
            return {};
        return hand;
    }
}
