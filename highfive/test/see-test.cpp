// The whole engine on drawn pictures: finds the hand, puts the joints where they are, sees nothing in an empty room.
// HIGHFIVE_MODELS is the folder with the two networks.
#include "../engine/gestures.hpp"
#include "pretend.hpp"

#include <cstdio>
#include <cstdlib>

using namespace highfive;

int main() {
    const char* where = std::getenv("HIGHFIVE_MODELS");
    std::string why;
    auto        t = Tracker::open(where ? where : "models", 2, why);
    if (!t) {
        std::fprintf(stderr, "%s\n", why.c_str());
        return 1;
    }
    constexpr int W = 320, H = 240;
    int           bad = 0;
    const auto    look = [&](const char* name, const pretend::Pose& p, pretend::Look l, bool open) {
        l.threads          = 2;
        const auto picture = pretend::draw(p, l, W, H);
        t->forget();
        std::optional<Hand> h;
        for (int i = 0; i < 2; ++i)
            h = t->look({Frame::RGB, W, H, W * 3, picture.rgb.data()});
        bool ok = h.has_value() == p.shown;
        if (h && p.shown) {
            const auto j = pretend::joints(p);
            double     off = 0;
            for (int i = 0; i < 21; ++i) {
                const auto s = pretend::onScreen(j[i], W, H, l);
                off += std::hypot(s[0] * W - h->at[i].x, s[1] * H - h->at[i].y) / 21;
            }
            const Shape s = shapeOf(*h);
            off /= s.meter * p.size;
            ok = off < 0.10 && (s.gap > 0.6) == open && (h->right > 0.5f) == !p.left && s.facing > 0.55;
            std::printf("%-12s joints off by %.0f%% of a palm, thumb to finger %.2f %s\n", name, 100 * off, s.gap, ok ? "" : "WRONG");
        } else
            std::printf("%-12s %s %s\n", name, h ? "a hand" : "no hand", ok ? "" : "WRONG");
        bad += !ok;
    };
    pretend::Pose open;
    open.x            = 0.11;
    pretend::Pose holds = open, left = open, none = open;
    holds.pinch = 1; // a pen, say
    left.left   = true;
    left.x      = -0.11;
    left.roll   = 15;
    none.shown  = false;
    pretend::Look plain, dim, dark;
    dim.bright = 0.3;
    dim.noise  = 0.02;
    dark.skin[0] = 0.36, dark.skin[1] = 0.23, dark.skin[2] = 0.17;
    dark.room = 1;
    look("open", open, plain, true);
    look("holds a pen", holds, dark, false);
    look("left, dim", left, dim, true);
    look("nobody", none, plain, true);
    return bad != 0;
}
