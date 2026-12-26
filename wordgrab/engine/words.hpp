// From a picture to words in the order a person reads them, with what a person would have typed between them.
#pragma once

#include "letters.hpp"
#include "lines.hpp"

#include <string>
#include <vector>

namespace wordgrab {

    struct Word {
        std::string text;
        std::string before; // what stands between this word and the one before it: a space, a new line and its indent, nothing
        Box         box;
        float       sure = 0;
        int         line = 0; // words on one line of the picture share a number
    };

    // Something a person may want by itself.
    struct Thing {
        std::string kind; // link, mail, phone, path, number, code, wifi, text (the last three can come from a QR code)
        std::string text; // what gets copied
        std::string note; // where a link goes, the name of a network, or the kind of barcode
        std::string open; // the full address, for links only
        int         first = -1, last = -1; // words, or -1 and -1 for a barcode
        Box         box;
    };

    struct Page {
        std::vector<Word>  words;
        std::vector<Thing> things;
    };

    Page readPage(const Picture&, const std::vector<Line>&, const Letters&, int threads);
    // Exposed for the tests.
    void findThings(Page&);
    bool link(const std::string& text, Thing&);
    void barcode(const std::string& text, const std::string& format, const Box&, Page&);
}
