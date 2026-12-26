// floppy_check W HX HY < pixels (premultiplied ARGB, W x W): shakes this pointer in every mix it is given, then
//   click  stands it over something clickable: how far it is from the theme's own picture, in 1/255
//   rest   leaves it alone: seconds until it is still
#include "../floppy/floppy.hpp"
#include <cstdio>
#include <cstdlib>
#include <vector>

int main(int argc, char** argv) {
    const int            W = atoi(argv[1]), SIDE = W * 4;
    const floppy::V2     HOT{atof(argv[2]), atof(argv[3])};
    std::vector<uint8_t> in(W * W * 4), out(SIDE * SIDE * 4);
    if (fread(in.data(), 1, in.size(), stdin) != in.size())
        return 1;
    const auto P = floppy::read(in.data(), W, W, HOT);
    printf("%s\n", !P ? "stiff" : !P->hand ? "arrow" : P->goofy ? "goofy hand" : "hand");
    for (int i = 4; P && i < argc; i++) {
        floppy::Arrow a(P->lean(), *floppy::Mix::parse(argv[i]));
        const auto    until_still = [&](bool clickable) {
            int n = 0;
            while (n < 6000 && (!a.settled() || !n))
                a.step(1 / 60., {}, clickable, false), n++;
            return n / 60.;
        };
        for (int k = 0; k < 90; k++)
            a.step(1 / 60., {.4 * std::sin(k * .9), .3 * std::cos(k * 1.3)}, false, false);
        const double UP = until_still(true);
        const int    AT = SIDE / 2;
        floppy::draw(a, *P, out.data(), SIDE, SIDE, {AT + .5, AT + .5}, 1);
        int off = 0;
        for (int y = 0; y < SIDE; y++)
            for (int x = 0; x < SIDE; x++)
                for (int c = 0; c < 4; c++) {
                    const int X = x - AT + (int)HOT.x, Y = y - AT + (int)HOT.y;
                    const int WANT = X >= 0 && Y >= 0 && X < W && Y < W ? in[(Y * W + X) * 4 + c] : 0;
                    off            = std::max(off, std::abs(WANT - out[(y * SIDE + x) * 4 + c]));
                }
        printf("click %d up %.2f rest %.2f\n", off, UP, until_still(false));
    }
}
