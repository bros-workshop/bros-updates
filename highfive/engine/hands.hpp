// Finds one hand in a camera picture and follows it.
//
// Searching runs the palm finder on the whole picture. Once a palm is found, only the landmark model runs, on an
// upright crop cut around where the hand was a moment ago, until it says the hand is gone.
#pragma once

#include "net.hpp"

#include <optional>

namespace highfive {

    // A picture that stays where it is. Nothing here keeps a copy of it.
    struct Frame {
        enum Kind { RGB, YUYV, NV12 };
        Kind           kind;
        int            w, h, stride;
        const uint8_t* data;
    };

    struct Mark {
        float x, y, z; // x and y in pixels of the picture; z in the same unit, smaller is nearer the camera
    };

    // Joints: 0 wrist, 1-4 thumb, 5-8 index, 9-12 middle, 13-16 ring, 17-20 little finger, each from its base to its tip.
    struct Hand {
        std::array<Mark, 21> at;
        std::array<Mark, 21> bones; // the same joints in meters around the middle of the hand, turned as the camera sees them
        float                sure;  // 0 to 1: that this is a hand
        float                right; // 0 to 1: that it is a right hand
        float                edge;  // pixels from the middle of the palm to the nearest side of the picture
        bool                 tips;  // the thumb and the index fingertip are inside the picture, not guessed
        bool                 fresh; // just found, not followed from the frame before
    };

    bool tipsInside(const Hand& hand, int w, int h);

    class Tracker {
      public:
        // `where` holds palm.net and marks.net.
        static std::unique_ptr<Tracker> open(const std::string& where, int threads, std::string& why);

        std::optional<Hand> look(const Frame& f);
        ~Tracker();
        // Overwrites what is left of the last picture.
        void                wipe() const { m_marks->wipe(); }
        void                forget() { m_box.reset(), m_dx = m_dy = 0; }
        bool                following() const { return m_box.has_value(); }
        const char*         kernels() const { return m_palm->kernels(); }
        size_t              bytes() const { return m_palm->bytes() + m_marks->bytes(); }

      private:
        struct Box {
            float x, y, size, turn; // middle, side and angle of the crop, in pixels and radians
        };
        explicit Tracker(int threads) : m_crew(threads) {}
        std::optional<Box>  search(const Frame& f);
        std::optional<Hand> read(const Frame& f, const Box& box);

        Crew                 m_crew;
        std::unique_ptr<Net> m_palm, m_marks;
        std::optional<Box>   m_box;                // around the hand it follows,
        float                m_dx = 0, m_dy = 0;   // which went this far since the look before
        int                  m_missed = 0;
    };
}
