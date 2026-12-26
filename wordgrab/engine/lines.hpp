// Finds the lines of text in a picture of a screen, in any color on any ground, and cuts each one out the way the
// reading network wants it: dark on light, one height, straight.
#pragma once

#include <cstdint>
#include <vector>

namespace wordgrab {

    struct Picture {
        const uint8_t* rgba = nullptr;
        int            w = 0, h = 0, stride = 0; // stride in bytes
    };

    struct Box {
        int  x0 = 0, y0 = 0, x1 = 0, y1 = 0; // x1 and y1 are the first pixels outside
        int  w() const { return x1 - x0; }
        int  h() const { return y1 - y0; }
        void add(const Box& o);
    };

    struct Ink { // one connected piece of a letter, a letter, or letters that touch
        Box   box;
        int   pixels = 0;
        float color[3] = {}; // its strongest part
    };

    struct Line {
        Box              box;            // around the ink
        std::vector<Ink> ink;            // from left to right, dots and commas included
        float            base = 0;       // where the letters stand
        float            tall = 0;       // a capital's height above it
        bool             guess = false;  // all letters are one height: small ones, or all capitals
        bool             light = false;  // light on dark
    };

    // A line cut out: `gray` has `height` rows. A column c of it is at left + c / scale in the picture.
    struct Strip {
        std::vector<uint8_t> gray;
        int                  width = 0;
        float                left = 0, scale = 1;
    };

    float middle(std::vector<float> v); // of a list that is not empty
    std::vector<Line> findLines(const Picture&);
    // `tall` is the capital height to assume, line.tall normally.
    Strip             cut(const Picture&, const Line&, float tall, int height);
}
