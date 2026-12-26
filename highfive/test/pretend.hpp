// Pretend hands for tests: a posable 3D hand, where its joints are, and a drawn camera picture of it.
// This is what stands in for the camera everywhere in the tests. All of it is drawn by draw-hand.cpp.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <string>
#include <vector>

namespace pretend {

    struct V3 {
        double x = 0, y = 0, z = 0;
        V3     operator+(V3 o) const { return {x + o.x, y + o.y, z + o.z}; }
        V3     operator-(V3 o) const { return {x - o.x, y - o.y, z - o.z}; }
        V3     operator*(double k) const { return {x * k, y * k, z * k}; }
    };
    inline double dot(V3 a, V3 b) { return a.x * b.x + a.y * b.y + a.z * b.z; }
    inline double len(V3 a) { return std::sqrt(dot(a, a)); }
    inline V3     unit(V3 a) { return a * (1 / std::max(1e-12, len(a))); }
    inline V3     cross(V3 a, V3 b) { return {a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x}; }
    inline V3     mix(V3 a, V3 b, double t) { return a + (b - a) * t; }

    // Camera space in meters: x right in the picture, y up, z toward the camera (so the hand is at negative z).
    // Angles in degrees. With all angles zero the palm faces the camera with the fingers up.
    struct Pose {
        double x = 0, y = 0, z = -0.55;   // the middle of the palm
        double yaw = 0, pitch = 0, roll = 0;
        double curl[4] = {6, 5, 6, 8};    // index, middle, ring, little: 0 straight, 90 closed
        double spread = 1;                // 1 is a relaxed open hand
        double pinch = 0;                 // 1: thumb and index fingertip touch
        double fist = 0;                  // 1: thumb over the closed fingers
        double size = 0.095;              // wrist to middle knuckle, in meters
        bool   left = false;
        bool   shown = true;
    };

    // The 21 joints in MediaPipe's order, in camera space.
    std::array<V3, 21> joints(const Pose& p);

    struct Look {
        double   skin[3] = {0.80, 0.58, 0.46};
        double   light[3] = {-0.4, 0.7, 0.6};
        double   bright = 1.0;     // 0.25 is a dim room
        double   noise = 0.012;
        int      room = 0;         // 0 wall and shelf, 1 bright window, 2 plain dark, 3 busy
        bool     person = true;    // someone sitting behind the hand
        bool     mug = false;      // the hand is around a mug
        double   blur = 0;         // seconds the shutter is open; only with a velocity
        unsigned seed = 1;
        double   fov = 62;         // degrees, side to side
        int      threads = 2;      // that draw it
    };

    // Where a point lands in a w x h picture, as fractions of the width and height.
    std::array<double, 2> onScreen(V3 p, int w, int h, const Look& look);

    struct Picture {
        int                  w, h;
        std::vector<uint8_t> rgb;
    };
    // `second` is another hand in the picture, `before` the pose one frame earlier (for motion blur).
    Picture draw(const Pose& p, const Look& look, int w, int h, const Pose* second = nullptr, const Pose* before = nullptr);

    // A few seconds of movement: where the hand is at each moment, and which way the cube should have turned by the end.
    struct Clip {
        std::string       name;
        double            seconds;
        std::vector<Pose> poses; // 60 a second
        std::vector<int>  turns; // 1 to the person's right, -1 to their left, in order
        const Pose&       at(double t) const { return poses[std::min(poses.size() - 1, (size_t)std::max(0.0, t * 60))]; }
    };
    // `seed` varies speed, place, size and habits.
    std::vector<Clip> deliberate(unsigned seed); // swipes, one or two
    std::vector<Clip> undone(unsigned seed);     // begun, and then stopped, taken back or lost: nothing turns
    std::vector<Clip> everyday(unsigned seed);   // nothing to do with the cube
    std::vector<Clip> tricky(unsigned seed);     // nor this, though it looks more like a swipe
}
