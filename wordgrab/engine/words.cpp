#include "words.hpp"

#include <algorithm>
#include <atomic>
#include <cmath>
#include <functional>
#include <map>
#include <numeric>
#include <regex>
#include <thread>

namespace wordgrab {
    namespace {
        struct Piece { // a line as it was read
            Box               box;
            float             base, tall, sure = 0, pitch = 0;
            bool              bullet = false, mono = false;
            std::vector<Word> words;
            int               letters = 0;
            float             color[3] = {};
        };

        bool wordy(const std::string& s) {
            return std::any_of(s.begin(), s.end(), [](unsigned char c) { return std::isalnum(c) || c >= 0x80; });
        }

        int length(const std::string& s) { // in characters
            return (int)std::count_if(s.begin(), s.end(), [](char c) { return ((unsigned char)c & 0xC0) != 0x80; });
        }

        float sureness(const std::vector<Letter>& r) {
            float sum = 0;
            int   n = 0;
            for (const Letter& l : r)
                if (l.text != " ")
                    sum += l.sure, ++n;
            return n ? sum / (float)n : 0;
        }

        // A bullet is a small solid dot at the middle of the letters with room after it.
        bool takeBullet(Line& l) {
            if (l.ink.size() < 3)
                return false;
            const Ink&  i   = l.ink[0];
            const float mid = l.base - (float)(i.box.y0 + i.box.y1) / 2, w = (float)i.box.w(), h = (float)i.box.h();
            if (h > l.tall * .62F || h < l.tall * .14F || w > h * 1.5F || h > w * 1.5F || mid < l.tall * .22F || mid > l.tall * .68F ||
                (float)i.pixels < w * h * .6F || (float)(l.ink[1].box.x0 - i.box.x1) < l.tall * .35F)
                return false;
            l.ink.erase(l.ink.begin());
            l.box = l.ink[0].box;
            for (const Ink& k : l.ink)
                l.box.add(k.box);
            return true;
        }

        // One doubtful letter among digits is the digit it looks like: a 4 with a flat top reads as an A.
        void digitsFirst(std::vector<Letter>& read) {
            for (size_t a = 0; a < read.size(); ++a) {
                size_t b = a;
                int    digits = 0, letters = 0;
                size_t odd = 0;
                for (; b < read.size() && read[b].text != " "; ++b) {
                    const unsigned char c = (unsigned char)read[b].text[0];
                    if (std::isdigit(c))
                        ++digits;
                    else if (std::isalpha(c) || c >= 0x80)
                        ++letters, odd = b;
                }
                constexpr std::string_view looks = "AZSBOlI", like = "4758011";
                const size_t               k = letters == 1 && digits > 0 ? looks.find(read[odd].text) : std::string_view::npos;
                if (k != std::string_view::npos && read[odd].sure < .9F)
                    read[odd].text = like[k];
                a = b;
            }
        }

        // Is there a space after a 1? In most fonts it is thin and keeps a whole digit's place, so the room beside it says little.
        bool spaceAfterOne(const Box& one, int next, float tall, char then) {
            return (float)next - std::max((float)one.x1, (float)one.x0 + tall * .6F) > tall * (then == '1' ? .42F : std::isdigit((unsigned char)then) ? .3F : .22F);
        }

        // Inside a number the picture says where the dots, commas and colons are: every digit is one piece of ink, every mark a small one.
        // A price without its dot is worse than no price.
        void markNumbers(std::vector<Letter>& read, const Line& l, float left, float scale) {
            const auto place = [&](const Letter& c) { return left + c.at / scale; };
            const auto digit = [](const Letter& c) { return c.text.size() == 1 && std::isdigit((unsigned char)c.text[0]); };
            const auto loose = [](const Letter& c) { return c.text == "." || c.text == "," || c.text == " " || c.text == ":"; };
            for (size_t a = 0; a < read.size(); ++a) {
                if (!digit(read[a]))
                    continue;
                size_t b = a, last = a, count = 1;
                while (b + 1 < read.size() && (digit(read[b + 1]) || (loose(read[b + 1]) && b - last < 2)))
                    if (digit(read[++b]))
                        last = b, ++count;
                const size_t after = last + 1;
                if (count < 2) {
                    a = last;
                    continue;
                }
                const float      from = place(read[a]) - l.tall * .55F, to = place(read[last]) + l.tall * .55F;
                std::vector<Ink> digits, marks;
                bool             odd = false;
                for (const Ink& k : l.ink) {
                    const float mid = (float)(k.box.x0 + k.box.x1) / 2;
                    if (mid < from || mid > to)
                        continue;
                    if ((float)k.box.h() > l.tall * .8F) {
                        // Digits that touch are one piece. All are about as wide as each other.
                        const int n = std::max(1, (int)std::lround((float)k.box.w() / (l.tall * .68F)));
                        for (int i = 0; i < n; ++i) {
                            digits.push_back(k);
                            digits.back().box.x0 = k.box.x0 + k.box.w() * i / n, digits.back().box.x1 = k.box.x0 + k.box.w() * (i + 1) / n;
                        }
                    }
                    else if ((float)k.box.h() < l.tall * .42F && (float)k.box.w() < l.tall * .42F)
                        marks.push_back(k);
                    else
                        odd = true;
                }
                if (odd || digits.size() != count) {
                    a = last;
                    continue;
                }
                std::vector<Letter> now;
                size_t              at = a;
                for (size_t d = 0; d < count; ++d) {
                    while (!digit(read[at]))
                        ++at;
                    now.push_back(read[at]);
                    if (d + 1 == count)
                        break;
                    const bool space = read[at + 1].text == " " || (at + 2 < read.size() && read[at + 2].text == " ");
                    const Ink *low = nullptr, *high = nullptr;
                    for (const Ink& m : marks)
                        if (m.box.x0 >= digits[d].box.x0 && m.box.x1 <= digits[d + 1].box.x1)
                            ((float)m.box.y1 > l.base - l.tall * .2F ? low : high) = &m;
                    Letter mark = read[at];
                    mark.text.clear();
                    if (low && high && std::abs(low->box.x0 - high->box.x0) <= std::max(1, (int)(l.tall * .15F)))
                        mark.text = ":";
                    else if (low && !high)
                        mark.text = (float)low->box.y1 > l.base + l.tall * .1F ? "," : ".";
                    else if (!low && !high && space &&
                             (float)(digits[d + 1].box.x0 - digits[d].box.x1) > l.tall * .36F && (read[at].text != "1" || spaceAfterOne(digits[d].box, digits[d + 1].box.x0, l.tall, l.tall * .5F > (float)digits[d + 1].box.w() ? '1' : '0')))
                        mark.text = " ";
                    if (high && !low) {
                        now.clear();
                        break;
                    }
                    if (!mark.text.empty()) {
                        const Ink*  k = low;
                        const float x = k ? (float)(k->box.x0 + k->box.x1) / 2 : (float)(digits[d].box.x1 + digits[d + 1].box.x0) / 2;
                        mark.at = (x - left) * scale;
                        now.push_back(mark);
                        if (k && space && (float)(digits[d + 1].box.x0 - k->box.x1) > l.tall * .3F) { // "24, 25"
                            mark.text = " ";
                            now.push_back(mark);
                        }
                    }
                    ++at;
                }
                if (now.empty()) {
                    a = last;
                    continue;
                }
                // A dot the network put behind the number when it stands inside it.
                if (after < read.size() && (read[after].text == "." || read[after].text == ",") &&
                    std::none_of(l.ink.begin(), l.ink.end(), [&](const Ink& k) {
                        return k.box.x0 >= digits.back().box.x1 - 1 && (float)k.box.x0 < (float)digits.back().box.x1 + l.tall * .6F && (float)k.box.h() < l.tall * .42F;
                    }))
                    read.erase(read.begin() + (ptrdiff_t)after);
                read.erase(read.begin() + (ptrdiff_t)a, read.begin() + (ptrdiff_t)after);
                read.insert(read.begin() + (ptrdiff_t)a, now.begin(), now.end());
                a += now.size() - 1;
            }
        }

        // A capital no taller than the small letters is a small letter: main.c, not Main.c.
        void smallLetters(std::vector<Letter>& read, const Line& l, float left, float scale) {
            // The network says about where a letter is, so the tallest thing near there speaks for it.
            const auto height = [&](const Letter& c) {
                const float x = left + c.at / scale;
                float       most = 0;
                for (const Ink& k : l.ink)
                    if ((float)k.box.x0 <= x + l.tall * .4F && (float)k.box.x1 >= x - l.tall * .4F)
                        most = std::max(most, l.base - (float)k.box.y0);
                return most;
            };
            std::vector<float> full;
            for (const Letter& c : read)
                if (c.text.size() == 1 && (std::isupper((unsigned char)c.text[0]) || std::isdigit((unsigned char)c.text[0]) || std::string_view("bdfhkl").find(c.text[0]) != std::string_view::npos))
                    if (const float h = height(c); h > 0)
                        full.push_back(h);
            if (full.size() < 4)
                return;
            const float capital = middle(full);
            for (Letter& c : read)
                if (c.text.size() == 1 && std::string_view("CMOPSUVWXZ").find(c.text[0]) != std::string_view::npos) // the ones with a small twin
                    if (const float h = height(c); h > 0 && h < capital * .84F)
                        c.text[0] = (char)std::tolower((unsigned char)c.text[0]);
        }

        // Square and curly brackets come in pairs. When the two ends differ, the surer one is right.
        void pairs(std::vector<Letter>& read) {
            std::vector<Letter*> open;
            for (Letter& c : read) {
                if (c.text == "[" || c.text == "{")
                    open.push_back(&c);
                else if ((c.text == "]" || c.text == "}") && !open.empty()) {
                    Letter&    o      = *open.back();
                    const bool square = (o.sure > c.sure ? o.text == "[" : c.text == "]");
                    o.text = square ? "[" : "{", c.text = square ? "]" : "}";
                    open.pop_back();
                }
            }
        }

        Piece readLine(const Picture& p, Line l, const Letters& net) {
            Piece out;
            out.bullet = takeBullet(l);
            out.box = l.box, out.base = l.base, out.tall = l.tall;
            for (const Ink& i : l.ink)
                for (int c = 0; c < 3; ++c)
                    out.color[c] += i.color[c] / (float)l.ink.size();
            Strip strip = cut(p, l, l.tall, net.height());
            if (strip.width > 6000) // wider than any line of text: a pattern
                return out;
            auto read = net.read(strip.gray.data(), strip.width);
            if (l.guess) {
                // Letters of one height: capitals and digits, or small letters whose capitals would be taller.
                const float tall  = l.tall * 1.37F;
                Strip       other = cut(p, l, tall, net.height());
                auto        again = net.read(other.gray.data(), other.width);
                if (sureness(again) > sureness(read) + .03F)
                    read = std::move(again), strip = std::move(other), out.tall = tall;
            }
            while (!read.empty() && read.back().text == " ")
                read.pop_back();
            while (!read.empty() && read.front().text == " ")
                read.erase(read.begin());
            if (read.empty())
                return out;
            digitsFirst(read);
            markNumbers(read, l, strip.left, strip.scale);
            smallLetters(read, l, strip.left, strip.scale);
            pairs(read);
            out.sure = sureness(read);
            if (read.size() == 1 && read[0].text.size() == 1 && std::isdigit((unsigned char)read[0].text[0])) // a digit is as tall as its ink
                out.tall = (float)l.box.h();

            // Where the ink has room, from left to right.
            struct Room {
                int from, to;
            };
            std::vector<Room> rooms;
            int               end = l.ink[0].box.x1;
            for (const Ink& i : l.ink) {
                if (i.box.x0 > end)
                    rooms.push_back({end, i.box.x0});
                end = std::max(end, i.box.x1);
            }
            const auto place = [&](const Letter& c) { return strip.left + c.at / strip.scale; };
            // The network likes a quote before a capital T. One that was never drawn goes.
            for (size_t i = 0; i < read.size();) {
                const std::string& t = read[i].text;
                if ((i == 0 || read[i - 1].text == " ") && (t == "'" || t == "‘" || t == "’") &&
                    std::none_of(l.ink.begin(), l.ink.end(), [&](const Ink& k) {
                        return (float)k.box.h() < l.tall * .6F && (float)k.box.y1 < l.base - l.tall * .35F && std::abs((float)(k.box.x0 + k.box.x1) / 2 - place(read[i])) < l.tall * .6F &&
                            std::none_of(l.ink.begin(), l.ink.end(), [&](const Ink& under) { // the dot of an i
                                return under.box.y0 >= k.box.y1 && under.box.x0 < k.box.x1 && under.box.x1 > k.box.x0;
                            });
                    }))
                    read.erase(read.begin() + (ptrdiff_t)i);
                else
                    ++i;
            }
            while (!read.empty() && read.back().text == " ") // it stood before the quote
                read.pop_back();
            // It also misses a space now and then. Room that is far wider than the rest of the line's is one.
            if (rooms.size() >= 4) {
                std::vector<float> widths, narrow;
                for (const Room& r : rooms) {
                    widths.push_back((float)(r.to - r.from));
                    if (widths.back() < l.tall * .3F)
                        narrow.push_back(widths.back());
                }
                // In a line of short words half the room is spaces. Letters set far apart have nearly no narrow room at all.
                const float usual = middle(widths), close = narrow.size() * 3 >= rooms.size() ? middle(narrow) : usual;
                // The spaces it did see say how wide one is here.
                std::vector<float> spaces;
                for (const Letter& c : read)
                    if (c.text == " ") {
                        float widest = 0;
                        for (const Room& r : rooms)
                            if (std::abs((float)(r.from + r.to) / 2 - place(c)) < l.tall * .4F)
                                widest = std::max(widest, (float)(r.to - r.from));
                        if (widest > 0)
                            spaces.push_back(widest);
                    }
                const float known = spaces.empty() ? 0 : middle(spaces);
                for (const Room& r : rooms) {
                    const float mid = (float)(r.from + r.to) / 2, wide = (float)(r.to - r.from);
                    const bool  clear = (wide >= l.tall * .34F && wide >= usual * 2.5F) || (wide >= l.tall * .42F && wide >= close * 2.5F);
                    const bool  alike = known > 0 && wide >= known * .74F && wide >= usual * 1.7F && wide >= l.tall * .22F;
                    size_t      at = 0;
                    while (at < read.size() && place(read[at]) < mid)
                        ++at;
                    // Digits stand evenly, so between two of them the room alone tells.
                    const bool number = at > 0 && at < read.size() && std::isdigit((unsigned char)read[at - 1].text[0]) && std::isdigit((unsigned char)read[at].text[0]);
                    if (!clear && !alike && !(number && wide >= l.tall * (read[at - 1].text == "1" || read[at].text == "1" ? .42F : .34F)))
                        continue;
                    // A space one letter off is this one, unless it has room of its own: "to a friend".
                    const auto off = [&](size_t k) {
                        return k < read.size() && read[k].text == " " && std::none_of(rooms.begin(), rooms.end(), [&](const Room& o) {
                            const float m = (float)(o.from + o.to) / 2;
                            return o.from != r.from && (float)(o.to - o.from) >= std::max(wide * .7F, close * 1.7F) &&
                                (std::abs(m - place(read[k])) < l.tall * .4F || (k > 0 && k + 1 < read.size() && m > place(read[k - 1]) && m < place(read[k + 1])));
                        });
                    };
                    if (at == 0 || at == read.size() || read[at].text == " " || read[at - 1].text == " " || off(at - 2) || off(at + 1))
                        continue;
                    if (read[at - 1].text == "1" && std::isalnum((unsigned char)read[at].text[0]) &&
                        std::any_of(l.ink.begin(), l.ink.end(), [&](const Ink& k) { return k.box.x1 == r.from && !spaceAfterOne(k.box, r.to, l.tall, read[at].text[0]); }))
                        continue;
                    Letter space = read[at];
                    space.text = " ", space.at = (mid - strip.left) * strip.scale;
                    read.insert(read.begin() + (ptrdiff_t)at, space);
                }
            }
            if (read.empty())
                return out;
            size_t     used  = 0;
            int        from  = l.box.x0;
            Word       word;
            float      sum = 0;
            int        n   = 0;
            const auto close = [&](int to) {
                // An O with nothing but digits around it is a zero.
                if (word.text.size() > 1 && std::any_of(word.text.begin(), word.text.end(), [](unsigned char c) { return std::isdigit(c); }) &&
                    std::none_of(word.text.begin(), word.text.end(), [](unsigned char c) { return (std::isalpha(c) && c != 'O') || c >= 0x80; }))
                    std::replace(word.text.begin(), word.text.end(), 'O', '0');
                word.box  = {from, l.box.y0, std::max(from + 1, to), l.box.y1};
                word.sure = n ? sum / (float)n : 0;
                out.words.push_back(word);
                out.letters += n;
                word = {}, sum = 0, n = 0;
            };
            for (size_t i = 0; i < read.size(); ++i) {
                if (read[i].text != " ") {
                    word.text += read[i].text, sum += read[i].sure, ++n;
                    continue;
                }
                if (n == 0)
                    continue;
                // The network says about where the space is, the picture says exactly.
                const float at = place(read[i]), a = place(read[i - 1]) - l.tall * .3F, b = place(read[i + 1]) + l.tall * .3F;
                int         best = -1;
                float       most = 0;
                for (size_t r = used; r < rooms.size(); ++r) {
                    const float mid = (float)(rooms[r].from + rooms[r].to) / 2;
                    if (mid < a || mid > b)
                        continue;
                    const float worth = (float)(rooms[r].to - rooms[r].from) - std::abs(mid - at) * .25F;
                    if (best < 0 || worth > most)
                        best = (int)r, most = worth;
                }
                if (best < 0 || (float)(rooms[best].to - rooms[best].from) < l.tall * .16F)
                    continue;
                close(rooms[best].from);
                from = rooms[best].to, used = (size_t)best + 1;
            }
            if (n)
                close(l.box.x1);
            // Letters of one width: a terminal or an editor.
            std::vector<float> pitches;
            for (const Word& w : out.words)
                if (const int c = length(w.text); c >= 4)
                    pitches.push_back(((float)w.box.w() + out.tall * .16F) / (float)c);
            if (!pitches.empty()) {
                std::nth_element(pitches.begin(), pitches.begin() + (ptrdiff_t)pitches.size() / 2, pitches.end());
                out.pitch = pitches[pitches.size() / 2];
            }
            return out;
        }

        // Spaces between two words in letters of one width. A comma leaves half of its own cell empty as well.
        size_t spaces(float gap, float pitch) { return (size_t)std::clamp((int)std::lround(gap / pitch - .35F), 1, 60); }

        int shared(int a0, int a1, int b0, int b1) { return std::min(a1, b1) - std::max(a0, b0); }

        // An icon beside a line reads as a letter or two nobody would type.
        void dropIcons(Piece& p) {
            if (p.words.size() == 1 && length(p.words[0].text) == 1) // its row and column will tell
                return;
            const auto odd = [&](const Word& w) {
                const int n = length(w.text);
                return (n <= 2 && w.sure < .62F) || (!wordy(w.text) && w.sure < .5F) || (n <= 2 && !wordy(w.text) && (float)w.box.w() > p.tall * 1.1F);
            };
            // A round button reads as an O, a box with a tick as an @, a closing cross as an x. They stand farther off than a word would.
            const auto button = [&](const Word& w, const Word& next) {
                return length(w.text) == 1 && std::string_view("OoXx©®@<>").find(w.text) != std::string_view::npos && (float)std::max(next.box.x0 - w.box.x1, w.box.x0 - next.box.x1) > p.tall * .7F;
            };
            while (!p.words.empty() && (odd(p.words.front()) || (p.words.size() > 1 && button(p.words[0], p.words[1]))))
                p.words.erase(p.words.begin());
            while (!p.words.empty() && (odd(p.words.back()) || (p.words.size() > 1 && button(p.words.back(), p.words.end()[-2]))))
                p.words.pop_back();
            if (p.words.empty())
                return;
            p.box = p.words.front().box;
            p.letters = 0;
            float sum = 0;
            for (const Word& w : p.words) {
                p.box.add(w.box);
                p.letters += length(w.text), sum += w.sure * (float)length(w.text);
            }
            p.sure = sum / (float)std::max(1, p.letters);
        }

        bool plausible(const Piece& p) {
            if (p.words.empty() || p.letters == 0)
                return false;
            int real = 0;
            for (const Word& w : p.words)
                for (unsigned char c : w.text)
                    real += std::isalnum(c) || (c >= 0xC3 && c != 0xE2); // an é is a letter. A dash, which may be a streak of light behind glass, isn't.
            if (real == 0 && p.letters < 6) // a line of dashes is long
                return false;
            if (real * 2 < p.letters && p.sure < .85F)
                return false;
            return p.sure > (p.letters <= 2 ? .86F : p.letters <= 4 ? .72F : .6F);
        }

        struct Block {
            Box              box;
            std::vector<int> pieces;
            bool             mono = false, table = false;
            float            pitch = 0, tall = 0;
        };

        // Lines under one another, with the same size and a shared edge, are one block of text.
        std::vector<Block> blocks(const std::vector<Piece>& all) {
            const int        n = (int)all.size();
            std::vector<int> parent(n);
            std::iota(parent.begin(), parent.end(), 0);
            const auto root = [&](int i) {
                while (parent[i] != i)
                    i = parent[i] = parent[parent[i]];
                return i;
            };
            for (int i = 0; i < n; ++i)
                for (int j = 0; j < n; ++j) {
                    const Piece &a = all[i], &b = all[j];
                    const float  tall = std::max(a.tall, b.tall), down = b.base - a.base;
                    if (i == j || std::min(a.tall, b.tall) < tall * .78F)
                        continue;
                    const bool mono = a.mono && b.mono && std::abs(a.pitch - b.pitch) < a.pitch * .07F;
                    if (std::abs(down) < tall * .3F) { // side by side
                        if (mono && b.box.x0 >= a.box.x1 && (float)(b.box.x0 - a.box.x1) < a.pitch * 16)
                            parent[root(j)] = root(i);
                        else if (b.box.x0 >= a.box.x1 && (float)(b.box.x0 - a.box.x1) < tall * 1.2F)
                            parent[root(j)] = root(i);
                        continue;
                    }
                    // The rows of a list may stand far apart when they start at the same place.
                    const bool list = std::abs(a.box.x0 - b.box.x0) <= std::max(2, (int)(tall * .25F)) && std::min(a.tall, b.tall) > tall * .88F;
                    if (down < 0 || down > tall * (mono || list ? 4.6F : 2.9F))
                        continue;
                    const int  both = shared(a.box.x0, a.box.x1, b.box.x0, b.box.x1);
                    const bool edge = std::abs(a.box.x0 - b.box.x0) < (int)(tall * .8F);
                    if (!edge && !(mono && (float)std::abs(a.box.x0 - b.box.x0) < a.pitch * 40) && both * 2 < std::min(a.box.w(), b.box.w()))
                        continue;
                    // Nothing else may stand between them.
                    bool clear = true;
                    for (int k = 0; k < n && clear; ++k)
                        clear = k == i || k == j || all[k].base <= a.base + tall * .3F || all[k].base >= b.base - tall * .3F ||
                            shared(all[k].box.x0, all[k].box.x1, std::max(a.box.x0, b.box.x0), std::min(a.box.x1, b.box.x1)) <= 0;
                    if (clear)
                        parent[root(j)] = root(i);
                }
            std::map<int, Block> found;
            for (int i = 0; i < n; ++i) {
                Block& b = found[root(i)];
                if (b.pieces.empty())
                    b.box = all[i].box;
                b.box.add(all[i].box);
                b.pieces.push_back(i);
            }
            std::vector<Block> out;
            for (auto& [_, b] : found) {
                float tall = 0;
                int   mono = 0;
                for (int i : b.pieces)
                    tall += all[i].tall, mono += all[i].mono;
                b.mono  = mono * 3 >= (int)b.pieces.size() * 2;
                b.tall  = tall / (float)b.pieces.size();
                b.pitch = 0;
                for (int i : b.pieces)
                    if (all[i].mono)
                        b.pitch += all[i].pitch / (float)mono;
                std::sort(b.pieces.begin(), b.pieces.end(), [&](int x, int y) {
                    if (std::abs(all[x].base - all[y].base) < b.tall * .3F)
                        return all[x].box.x0 < all[y].box.x0;
                    return all[x].base < all[y].base;
                });
                out.push_back(std::move(b));
            }
            return out;
        }

        // Would the first word of `next` have fitted at the end of `line`? If not, the line was broken by the window, not by a person.
        bool wrapped(const Piece& line, const Piece& next, const Block& b, bool flows) {
            if (next.bullet || line.words.size() < 4 || next.base - line.base > b.tall * 2.6F || std::abs(line.tall - next.tall) > b.tall * .15F)
                return false;
            // A heading in its own color stands on its own line.
            if (std::max({std::abs(line.color[0] - next.color[0]), std::abs(line.color[1] - next.color[1]), std::abs(line.color[2] - next.color[2])}) > 70)
                return false;
            const unsigned char first = (unsigned char)next.words[0].text[0];
            const std::string&  last  = line.words.back().text;
            if (std::isdigit(first) && next.words[0].text.find_first_of(".)") != std::string::npos) // 1. 2. 3.
                return false;
            if (last.ends_with(":"))
                return false;
            if (last.find_first_of(".!?") == last.size() - 1 && std::isupper(first) && next.words.size() < 3)
                return false;
            // A line that goes on with a small letter is running text. One that starts anew may be the next item of a list.
            return ((flows || std::islower(first)) && (float)line.box.x1 + (float)next.words[0].box.w() + b.tall * .35F > (float)b.box.x1);
        }

        bool flowing(const Block& b, const std::vector<Piece>& all) {
            for (size_t i = 0; i + 1 < b.pieces.size(); ++i)
                if (wrapped(all[b.pieces[i]], all[b.pieces[i + 1]], b, false))
                    return true;
            return false;
        }

        // Side by side with rows at the same heights: a table, read across.
        void joinTables(std::vector<Block>& all, const std::vector<Piece>& pieces) {
            for (bool again = true; again;) {
                again = false;
                for (size_t i = 0; i < all.size() && !again; ++i)
                    for (size_t j = 0; j < all.size() && !again; ++j) {
                        Block &a = all[i], &b = all[j];
                        if (i == j || a.mono || b.mono || b.box.x0 < a.box.x0 || shared(a.box.y0, a.box.y1, b.box.y0, b.box.y1) <= 0 || flowing(a, pieces) || flowing(b, pieces))
                            continue;
                        int  same = 0;
                        bool free = true;
                        std::vector<bool> on(b.pieces.size());
                        for (int x : a.pieces)
                            for (size_t y = 0; y < b.pieces.size(); ++y)
                                if (const Piece &c = pieces[x], &d = pieces[b.pieces[y]]; std::abs(c.base - d.base) < a.tall * .3F)
                                    ++same, on[y] = true, free &= shared(c.box.x0, c.box.x1, d.box.x0, d.box.x1) <= 0;
                        // A column may also stand between two that are joined already, with every cell in one of their rows.
                        if (b.box.x0 < a.box.x1 && !(a.table && free && std::count(on.begin(), on.end(), true) == (ptrdiff_t)on.size()))
                            continue;
                        if ((same < 2 && b.pieces.size() > 1) || same * 10 < (int)std::min(a.pieces.size(), b.pieces.size()) * 7 || same == 0 ||
                            (b.pieces.size() == 1 && !a.table))
                            continue;
                        a.pieces.insert(a.pieces.end(), b.pieces.begin(), b.pieces.end());
                        a.box.add(b.box);
                        a.table = true;
                        std::sort(a.pieces.begin(), a.pieces.end(), [&](int x, int y) {
                            if (std::abs(pieces[x].base - pieces[y].base) < a.tall * .3F)
                                return pieces[x].box.x0 < pieces[y].box.x0;
                            return pieces[x].base < pieces[y].base;
                        });
                        all.erase(all.begin() + (ptrdiff_t)j);
                        again = true;
                    }
            }
        }

        // Cut the page where nothing crosses: first into parts one above the other, then into parts side by side.
        void order(std::vector<Block> some, std::vector<Block>& out) {
            if (some.size() < 2) {
                out.insert(out.end(), some.begin(), some.end());
                return;
            }
            for (bool down : {true, false}) {
                std::sort(some.begin(), some.end(), [&](const Block& a, const Block& b) { return down ? a.box.y0 < b.box.y0 : a.box.x0 < b.box.x0; });
                int end = down ? some[0].box.y1 : some[0].box.x1;
                for (size_t i = 1; i < some.size(); ++i) {
                    if ((down ? some[i].box.y0 : some[i].box.x0) >= end - 2) {
                        order({some.begin(), some.begin() + (ptrdiff_t)i}, out);
                        order({some.begin() + (ptrdiff_t)i, some.end()}, out);
                        return;
                    }
                    end = std::max(end, down ? some[i].box.y1 : some[i].box.x1);
                }
            }
            std::sort(some.begin(), some.end(), [](const Block& a, const Block& b) { return a.box.y0 != b.box.y0 ? a.box.y0 < b.box.y0 : a.box.x0 < b.box.x0; });
            out.insert(out.end(), some.begin(), some.end());
        }
    }

    // Two thin letters in a row are easy to take for others. The words around them tell.
    static void asTyped(Word& w, const Word* last, const Word* next) {
        const auto small = [](const Word* x) { return x && std::islower((unsigned char)x->text[0]); };
        if (w.text == "|" && small(next) && next->line == w.line && (!last || last->line != w.line || std::string_view(".,!?").find(last->text.back()) != std::string_view::npos))
            w.text = "I";
        for (std::string_view odd : {"Ctril+", "Ctri+", "Ctr1+", "CtrI+"})
            if (w.text.starts_with(odd))
                w.text.replace(0, odd.size(), "Ctrl+");
    }

    Page readPage(const Picture& p, const std::vector<Line>& lines, const Letters& net, int threads) {
        std::vector<Piece> read(lines.size());
        std::vector<int>   turn(lines.size());
        std::iota(turn.begin(), turn.end(), 0);
        // The longest first, so no thread is left with one at the end.
        std::sort(turn.begin(), turn.end(), [&](int a, int b) {
            return (float)lines[a].box.w() / lines[a].tall > (float)lines[b].box.w() / lines[b].tall;
        });
        std::atomic<size_t> next{0};
        const auto          work = [&] {
            for (size_t i; (i = next++) < turn.size();) {
                Piece& out = read[turn[i]];
                out        = readLine(p, lines[turn[i]], net);
                dropIcons(out);
            }
        };
        std::vector<std::thread> crew;
        for (int t = 1; t < std::min(threads, (int)lines.size()); ++t)
            crew.emplace_back(work);
        work();
        for (auto& t : crew)
            t.join();

        // The same place can be found twice: dark and light, or in two sizes. The one that reads better stays.
        std::vector<Piece> kept;
        std::sort(read.begin(), read.end(), [](const Piece& a, const Piece& b) { return (a.sure - .5F) * (float)a.letters > (b.sure - .5F) * (float)b.letters; });
        const auto taken = [&](const Piece& a) {
            return std::any_of(kept.begin(), kept.end(), [&](const Piece& b) {
                const int w = shared(a.box.x0, a.box.x1, b.box.x0, b.box.x1), h = shared(a.box.y0, a.box.y1, b.box.y0, b.box.y1);
                return w > 0 && h > 0 && (int64_t)w * h * 3 > std::min((int64_t)a.box.w() * a.box.h(), (int64_t)b.box.w() * b.box.h());
            });
        };
        const auto lone = [](const Piece& a) { return a.words.size() == 1 && a.words[0].text.size() == 1 ? (unsigned char)a.words[0].text[0] : (unsigned char)0; };
        // Under or over a digit that is plain to see, in the same column, a doubtful one is a digit too.
        const auto column = [&](const Piece& a) {
            return std::any_of(read.begin(), read.end(), [&](const Piece& b) {
                return std::isdigit(lone(b)) && b.sure > .8F && std::abs(b.base - a.base) > b.tall && std::abs((float)a.box.h() - b.tall) < b.tall * .15F &&
                    (std::abs(a.box.x0 + a.box.x1 - b.box.x0 - b.box.x1) < (int)b.tall || std::abs(a.box.x0 - b.box.x0) < 3 || std::abs(a.box.x1 - b.box.x1) < 3);
            });
        };
        for (Piece& a : read)
            if (constexpr std::string_view looks = "AZSBOolI", like = "47580011"; lone(a) && (a.sure < .9F || lone(a) == 'O' || lone(a) == 'o') && looks.find((char)lone(a)) != std::string_view::npos && column(a))
                a.words[0].text = like[looks.find((char)lone(a))], a.tall = (float)a.box.h();
        std::vector<Piece> alone;
        std::vector<bool>  cell(read.size());
        for (size_t i = 0; i < read.size(); ++i)
            cell[i] = std::isdigit(lone(read[i])) && read[i].sure > .3F && (read[i].sure > .62F || column(read[i]));
        for (size_t i = 0; i < read.size(); ++i) {
            Piece& a = read[i];
            if (cell[i] || (std::isalpha(lone(a)) && a.sure > .8F && std::string_view("OoXx").find((char)lone(a)) == std::string_view::npos))
                alone.push_back(std::move(a));
            else if (!std::isalnum(lone(a)) && plausible(a) && !taken(a))
                kept.push_back(std::move(a));
        }
        // One letter by itself may be a speck of a picture. In a row with other words it's a cell of a table.
        for (Piece& a : alone)
            if (!taken(a) && std::any_of(kept.begin(), kept.end(), [&](const Piece& b) {
                    return std::abs(a.base - b.base) < b.tall * .2F && std::abs(a.tall - b.tall) < b.tall * .15F;
                }))
                kept.push_back(std::move(a));

        // One width for every letter shows when many words agree on it, short ones too.
        const auto fits = [](const Word& w, float pitch) {
            const float cells = (float)length(w.text), wide = (float)w.box.w() / pitch;
            return wide > cells - 1.F && wide < cells + .2F;
        };
        for (Piece& a : kept) {
            int near = 0, all = 0, words = 0, fit = 0, every = 0;
            for (const Piece& b : kept)
                if (a.pitch > 0 && std::abs(b.tall - a.tall) < a.tall * .12F)
                    for (const Word& w : b.words) {
                        const int c = length(w.text);
                        every += c, fit += fits(w, a.pitch) ? c : 0;
                        // Digits have one width in most fonts, so they say nothing.
                        if (c >= 4 && std::count_if(w.text.begin(), w.text.end(), [](unsigned char x) { return std::isalpha(x) || x >= 0xC0; }) * 2 > c) {
                            const float each = ((float)w.box.w() + b.tall * .16F) / (float)c;
                            all += c, near += std::abs(each - a.pitch) < a.pitch * .05F ? c : 0, ++words;
                        }
                    }
            a.mono = words >= 3 && all >= 14 && near * 4 >= all * 3 && fit * 4 >= every * 3;
        }
        // A short piece can't tell by itself. It counts when every word in it fits the width the others agree on.
        std::vector<float> widths;
        std::vector<float> joins(kept.size());
        for (size_t i = 0; i < kept.size(); ++i) {
            Piece& a = kept[i];
            widths.clear();
            for (const Piece& b : kept)
                if (b.mono && std::abs(b.tall - a.tall) < a.tall * .16F)
                    widths.push_back(b.pitch);
            if (widths.empty())
                continue;
            const float pitch = middle(widths);
            if (a.mono || std::all_of(a.words.begin(), a.words.end(), [&](const Word& w) { return fits(w, pitch); }))
                joins[i] = pitch;
        }
        for (size_t i = 0; i < kept.size(); ++i)
            if ((kept[i].mono = joins[i] > 0))
                kept[i].pitch = joins[i];

        std::vector<Block> found = blocks(kept), sorted;
        joinTables(found, kept);
        order(found, sorted);

        Page page;
        int  line = 0;
        for (size_t b = 0; b < sorted.size(); ++b) {
            const Block& block = sorted[b];
            const Piece* last  = nullptr;
            const bool   flows = flowing(block, kept);
            for (int i : block.pieces) {
                Piece&      a = kept[i];
                std::string before;
                if (!last) {
                    if (b > 0) {
                        const Box& up = sorted[b - 1].box;
                        const bool close = block.box.y0 >= up.y1 && (float)(block.box.y0 - up.y1) < std::min(block.tall, sorted[b - 1].tall) * 1.9F;
                        const bool level = std::abs((float)(block.box.y0 + block.box.y1 - up.y0 - up.y1)) < block.tall && block.pieces.size() == 1;
                        before           = level ? " " : close ? "\n" : "\n\n";
                    }
                } else if (std::abs(a.base - last->base) < block.tall * .3F) {
                    const float gap = (float)(a.box.x0 - last->box.x1);
                    before          = block.mono ? std::string(spaces(gap, block.pitch), ' ') : block.table ? "\t" : " ";
                } else if (!block.mono && !block.table && wrapped(*last, a, block, flows))
                    before = last->words.back().text.ends_with("-") && length(last->words.back().text) > 1 ? "" : " ";
                else
                    before = block.mono && a.base - last->base > block.tall * 3.1F ? "\n\n" : "\n";
                if (block.mono && (!last || before[0] == '\n'))
                    before += std::string((size_t)std::clamp((int)std::lround((float)(a.box.x0 - block.box.x0) / block.pitch), 0, 120), ' ');
                if (a.bullet)
                    before += "• ";
                if (last && std::abs(a.base - last->base) >= block.tall * .3F)
                    ++line;
                else if (!last && b > 0)
                    ++line;
                for (size_t w = 1; block.mono && w < a.words.size();)
                    if ((float)(a.words[w].box.x0 - a.words[w - 1].box.x1) < block.pitch * .8F) { // a dot leaves room in its cell, a space a whole one
                        Word& left = a.words[w - 1];
                        const auto m = (float)length(left.text), n = (float)length(a.words[w].text);
                        left.sure = (left.sure * m + a.words[w].sure * n) / (m + n);
                        left.text += a.words[w].text;
                        left.box.add(a.words[w].box);
                        a.words.erase(a.words.begin() + (ptrdiff_t)w);
                    } else
                        ++w;
                for (size_t w = 0; w < a.words.size(); ++w) {
                    Word& word = a.words[w];
                    word.line  = line;
                    if (w == 0)
                        word.before = before;
                    else
                        word.before = block.mono ? std::string(spaces((float)(word.box.x0 - a.words[w - 1].box.x1), block.pitch), ' ') : " ";
                    if (block.mono) // code and commands are typed with straight quotes
                        for (const char* curly : {"‘", "’", "“", "”"})
                            for (size_t at; (at = word.text.find(curly)) != std::string::npos;)
                                word.text.replace(at, 3, curly[2] < '\x9A' ? "'" : "\"");
                    page.words.push_back(word);
                }
                last = &a;
            }
        }
        for (size_t i = 0; i < page.words.size(); ++i)
            asTyped(page.words[i], i ? &page.words[i - 1] : nullptr, i + 1 < page.words.size() ? &page.words[i + 1] : nullptr);
        findThings(page);
        return page;
    }

    // ---- things a person may want by themselves

    namespace {
        const char* const ENDINGS = "com|org|net|edu|gov|mil|io|dev|app|co|me|tv|gg|ai|us|uk|ca|de|fr|nl|eu|au|nz|jp|in|es|it|ch|at|se|no|dk|fi|pl|br|info|xyz|site|online|shop|store|tech|cloud|page|link|wiki|news|games|moe|sh|fm|to|ly|be";

        std::string trimmed(std::string s) {
            while (!s.empty() && std::string_view(".,;:!?'\"").find(s.back()) != std::string_view::npos)
                s.pop_back();
            for (const auto& [open, close] : {std::pair{'(', ')'}, {'[', ']'}, {'<', '>'}, {'"', '"'}, {'\'', '\''}})
                if (!s.empty() && s.front() == open) {
                    s.erase(0, 1);
                    if (!s.empty() && s.back() == close)
                        s.pop_back();
                }
            while (!s.empty() && s.back() == ')' && std::count(s.begin(), s.end(), ')') > std::count(s.begin(), s.end(), '('))
                s.pop_back();
            while (!s.empty() && std::string_view(".,;:!?").find(s.back()) != std::string_view::npos)
                s.pop_back();
            return s;
        }
    }

    bool link(const std::string& text, Thing& out) {
        static const std::regex full(R"(^(https?)://([^/?#\s]+)([/?#]\S*)?$)", std::regex::icase);
        static const std::regex bare("^((?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\\.)+(?:" + std::string(ENDINGS) + "))(:[0-9]+)?(/\\S*)?$", std::regex::icase);
        std::smatch             m;
        // A browser takes a backslash for a slash, so what follows an @ after one isn't where the link goes.
        if (text.find('\\') != std::string::npos)
            return false;
        if (std::regex_match(text, m, full)) {
            std::string host = m[2];
            // What stands before an @ is a name, not the place the link goes.
            host = host.substr(host.find('@') == std::string::npos ? 0 : host.rfind('@') + 1);
            // Letters from other alphabets can pass for these. The text is still there to copy.
            if (host.empty() || host.find('.') == std::string::npos || std::any_of(host.begin(), host.end(), [](unsigned char c) { return c >= 0x80; }))
                return false;
            out.open = text, out.note = host;
        } else if (std::regex_match(text, m, bare)) {
            const std::string host = m[1];
            if (!m[3].matched && !host.starts_with("www.") && std::count(host.begin(), host.end(), '.') == 1 && length(host) < 5)
                return false;
            out.open = "https://" + text, out.note = host;
        } else
            return false;
        std::transform(out.note.begin(), out.note.end(), out.note.begin(), [](unsigned char c) { return (char)std::tolower(c); });
        // The end of a host says whose it is, and the tray has room for about this much.
        if (constexpr size_t ROOM = 24; out.note.size() > ROOM)
            out.note = "…" + out.note.substr(out.note.size() - ROOM);
        out.kind = "link", out.text = text;
        return true;
    }

    void findThings(Page& page) {
        static const std::regex mail(R"(^[\w.+%-]+@[\w-]+(\.[\w-]+)+$)");
        static const std::regex path(R"(^((~|/[\w.@+-]+)(/[\w.@+ -]+)+/?|[A-Za-z]:\\[^\s"<>|]+)$)");
        static const std::regex date(R"(^(\d{4}[-/.]\d{1,2}[-/.]\d{1,2}|\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4})$)");
        static const std::regex phone(R"((^|\s)(\+?\(?\d[\d ().-]{5,20}\d)(?=$|[\s,.;:!?)]))");
        static const std::regex address(R"(^\d{1,3}(\.\d{1,3}){3}(:\d+)?$)");
        static const std::regex number(R"(^[$€£#]?\d[\d.,]*%?$)");
        static const std::regex code(R"(^[A-Za-z0-9]+([-_][A-Za-z0-9]+)*$)");
        const auto              known = [&](const std::string& text) {
            return std::any_of(page.things.begin(), page.things.end(), [&](const Thing& t) { return t.text == text; });
        };
        const auto keep = [&](Thing t, int first, int last) {
            if (known(t.text))
                return;
            t.first = first, t.last = last, t.box = page.words[first].box;
            for (int i = first; i <= last; ++i)
                t.box.add(page.words[i].box);
            page.things.push_back(std::move(t));
        };
        const int         n = (int)page.words.size();
        std::vector<bool> taken(n);
        // Telephone numbers run over several words of one line.
        for (int from = 0; from < n;) {
            int         to = from;
            std::string row;
            std::vector<int> starts;
            while (to < n && page.words[to].line == page.words[from].line) {
                if (to > from)
                    row += ' ';
                starts.push_back((int)row.size());
                row += page.words[to++].text;
            }
            for (std::sregex_iterator i(row.begin(), row.end(), phone), end; i != end; ++i) {
                std::string text = (*i)[2];
                const int   digits = (int)std::count_if(text.begin(), text.end(), [](unsigned char c) { return std::isdigit(c); });
                const bool  shaped = text[0] == '+' || std::regex_search(text, std::regex(R"((^|\D)\d{3}\)?[ .-]*\d{3}[ .-]\d{4}$|^\d{3}-\d{4}$|^0\d{2,4}[ /-]\d{3})"));
                if (digits < 7 || digits > 15 || !shaped || std::regex_match(text, date) || std::regex_match(text, address) || (text.find('(') != std::string::npos) != (text.find(')') != std::string::npos))
                    continue;
                const int at = (int)i->position(2), stop = at + (int)text.size();
                int       a = 0, b = 0;
                for (int k = 0; k < (int)starts.size(); ++k) {
                    if (starts[k] <= at)
                        a = k;
                    if (starts[k] < stop)
                        b = k;
                }
                for (int k = a; k <= b; ++k)
                    taken[from + k] = true;
                keep({"phone", text, "", "", -1, -1, {}}, from + a, from + b);
            }
            from = to;
        }
        for (int i = 0; i < n; ++i) {
            if (taken[i])
                continue;
            const std::string text = trimmed(page.words[i].text);
            const int         digits = (int)std::count_if(text.begin(), text.end(), [](unsigned char c) { return std::isdigit(c); });
            const int         size = length(text);
            const bool        upper = std::any_of(text.begin(), text.end(), [](unsigned char c) { return std::isupper(c); });
            const bool        lower = std::any_of(text.begin(), text.end(), [](unsigned char c) { return std::islower(c); });
            Thing             t;
            if (size < 4)
                continue;
            if (std::regex_match(text, mail))
                keep({"mail", text, "", "", -1, -1, {}}, i, i);
            else if (link(text, t))
                keep(t, i, i);
            else if (size >= 5 && std::regex_match(text, path) && wordy(text))
                keep({"path", text, "", "", -1, -1, {}}, i, i);
            else if (std::regex_match(text, address) || (digits >= 4 && std::regex_match(text, number)))
                keep({"number", text, "", "", -1, -1, {}}, i, i);
            // Serial numbers, keys and passwords: letters and digits mixed in a way no word is.
            else if (size >= 6 && digits >= 2 && (upper || lower) && std::regex_match(text, code) && !std::regex_match(text, date))
                keep({"code", text, "", "", -1, -1, {}}, i, i);
        }
        // What a person most likely came for, first.
        const auto rank = [](const Thing& t) {
            const char* const kinds[] = {"wifi", "text", "link", "mail", "phone", "code", "number", "path"};
            return std::find(std::begin(kinds), std::end(kinds), t.kind) - std::begin(kinds) - (t.first < 0 ? 10 : 0);
        };
        std::stable_sort(page.things.begin(), page.things.end(), [&](const Thing& a, const Thing& b) { return rank(a) < rank(b); });
    }

    void barcode(const std::string& text, const std::string& format, const Box& box, Page& page) {
        Thing t;
        if (text.empty())
            return;
        if (text.starts_with("WIFI:")) {
            std::map<char, std::string> field;
            std::string                 value;
            char                        name = 0;
            for (size_t i = 5; i < text.size(); ++i) {
                if (text[i] == '\\' && i + 1 < text.size())
                    value += text[++i];
                else if (text[i] == ':' && !name && value.size() == 1)
                    name = value[0], value.clear();
                else if (text[i] == ';') {
                    if (name)
                        field[name] = value;
                    name = 0, value.clear();
                } else
                    value += text[i];
            }
            t.kind = "wifi", t.text = field['P'], t.note = field['S'];
            if (t.text.empty())
                t.text = t.note;
        } else if (!link(text, t))
            t.kind = "text", t.text = text;
        if (t.kind == "text")
            t.note = format;
        t.box = box;
        // Words that were read out of the pattern itself are noise.
        const auto inside = [&](const Box& b) { return (b.x0 + b.x1) / 2 > box.x0 && (b.x0 + b.x1) / 2 < box.x1 && (b.y0 + b.y1) / 2 > box.y0 && (b.y0 + b.y1) / 2 < box.y1; };
        std::vector<int> moved(page.words.size(), -1);
        std::vector<Word> words;
        std::string       owed;
        for (size_t i = 0; i < page.words.size(); ++i) {
            if (inside(page.words[i].box)) {
                if (page.words[i].before.size() > owed.size())
                    owed = page.words[i].before;
                continue;
            }
            moved[i] = (int)words.size();
            words.push_back(page.words[i]);
            if (owed.size() > words.back().before.size())
                words.back().before = owed;
            owed.clear();
        }
        if (!words.empty())
            words[0].before.erase(0, words[0].before.find_first_not_of('\n') == std::string::npos ? words[0].before.size() : words[0].before.find_first_not_of('\n'));
        std::vector<Thing> things{t};
        for (Thing& k : page.things)
            if (k.first < 0 || (moved[k.first] >= 0 && moved[k.last] >= 0)) {
                if (k.first >= 0)
                    k.first = moved[k.first], k.last = moved[k.last];
                things.push_back(k);
            }
        page.words = std::move(words), page.things = std::move(things);
    }
}
