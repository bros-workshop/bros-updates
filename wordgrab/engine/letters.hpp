// Reads one line of text with the network packed by tools/pack-letters.py: a small window, a pool, and layers that remember
// what came before. Whole numbers go in, one line comes out. Safe to use from several threads at once.
#pragma once

#include <cstdint>
#include <memory>
#include <string>
#include <vector>

namespace wordgrab {

    struct Letter {
        std::string text;
        float       at;   // where in the picture, in its pixels
        float       sure; // 0 to 1
    };

    class Letters {
      public:
        // Null, with the reason in `why`, when the file is missing or not one of ours.
        static std::unique_ptr<Letters> load(const std::string& path, std::string& why);

        int                 height() const { return m_height; }
        // `gray` is height() rows of `width` pixels, dark letters (0) on a light ground (255).
        std::vector<Letter> read(const uint8_t* gray, int width) const;
        // Whether the network has ever seen this character.
        bool                knows(const std::string& letter) const;

      private:
        struct Table {
            int                  rows = 0, columns = 0, step = 0; // columns without the bias, step is padded
            std::vector<int8_t>  weights;
            std::vector<int32_t> bias;
            std::vector<float>   scale;
        };
        struct Layer {
            uint32_t           kind, in, out, a, b;
            std::vector<Table> tables;
        };
        void                     apply(const Table&, const int8_t* in, int32_t* sums, float* out) const;
        void                     remember(const Layer&, const int8_t* in, int steps, bool back, bool lastOnly, int8_t* out) const;

        int                      m_height = 0, m_blank = 0;
        std::vector<std::string> m_alphabet;
        std::vector<Layer>       m_layers;
    };
}
