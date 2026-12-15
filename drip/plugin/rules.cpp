#include "rules.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <format>

namespace hyprdrip {
    namespace rules {
        std::string trim(const std::string& s) {
            const auto B = s.find_first_not_of(" \t\r\n");
            if (B == std::string::npos)
                return "";
            const auto E = s.find_last_not_of(" \t\r\n");
            return s.substr(B, E - B + 1);
        }

        std::string lower(std::string s) {
            std::ranges::transform(s, s.begin(), [](unsigned char c) { return (char)std::tolower(c); });
            return s;
        }

        std::vector<std::string> splitAny(const std::string& s, const char* seps) {
            std::vector<std::string> out;
            std::string              cur;
            for (char c : s) {
                if (std::strchr(seps, c)) {
                    if (!cur.empty())
                        out.push_back(cur);
                    cur.clear();
                } else
                    cur += c;
            }
            if (!cur.empty())
                out.push_back(cur);
            return out;
        }

        bool parseSeconds(const std::string& s, float& out) {
            char*       end = nullptr;
            const float V   = std::strtof(s.c_str(), &end);
            if (end == s.c_str() || !std::isfinite(V) || V < 0.F)
                return false;
            out = V == 0.F ? 0.F : std::clamp(V, 0.15F, 10.F);
            return true;
        }
    }

    namespace config {
        using rules::lower;
        using rules::parseSeconds;
        using rules::splitAny;
        using rules::trim;

    bool parsePalette(const std::string& src, SPalette& out) {
        SPalette p;
        int      n = 0;
        for (auto tok : splitAny(src, " \t,;")) {
            tok = lower(tok);
            if (tok.starts_with("rgb(") && tok.ends_with(")"))
                tok = tok.substr(4, tok.size() - 5);
            if (tok.starts_with("#"))
                tok = tok.substr(1);
            if (tok.starts_with("0x"))
                tok = tok.substr(2);
            if (tok.size() == 8) // aarrggbb (Hyprland style) or rrggbbaa: take the color part
                tok = tok.starts_with("ff") ? tok.substr(2) : tok.substr(0, 6);
            if (tok.size() != 6 || tok.find_first_not_of("0123456789abcdef") != std::string::npos)
                return false;
            if (n >= 8)
                break;
            const unsigned long V = std::strtoul(tok.c_str(), nullptr, 16);
            p.rgb[n][0]           = ((V >> 16) & 0xff) / 255.F;
            p.rgb[n][1]           = ((V >> 8) & 0xff) / 255.F;
            p.rgb[n][2]           = (V & 0xff) / 255.F;
            n++;
        }
        if (n < 2)
            return false;
        for (int i = n; i < 8; i++)
            std::copy(p.rgb[i % n], p.rgb[i % n] + 3, p.rgb[i]);
        p.n = n;
        out = p;
        return true;
    }

    std::optional<SFire> parseFire(const std::string& src) {
        const auto name = lower(trim(src));
        SFire fire;
        if (name == "inferno")
            return fire;
        if (name == "spirit" || name == "blue")
            fire.variant = 1;
        else if (name == "hellfire" || name == "green")
            fire.variant = 2;
        else if (name == "palette" || name == "deck" || name == "rainbow") {
            fire.variant = 3;
            fire.rainbow = name == "rainbow";
        } else {
            const auto colors = name == "custom" ? "#2affaa #a039ff" : name;
            const auto stops = splitAny(colors, " \t,");
            if (stops.size() < 2 || stops.size() > 4 ||
                std::ranges::any_of(stops, [](const auto& stop) {
                    return stop.size() != 7 || stop.front() != '#' ||
                           stop.find_first_not_of("0123456789abcdef", 1) != std::string::npos;
                }) || !parsePalette(colors, fire.stops))
                return std::nullopt;
            fire.variant = 4;
        }
        return fire;
    }

    std::optional<SEffectSelection> parseSelection(const std::string& src, bool open) {
        const auto S = lower(trim(src));
        SEffectSelection selection;
        if (S.empty() || S == "none" || S == "off")
            return selection;
        if (S == "random") {
            selection.legacyRandom = true;
            return selection;
        }
        const auto names = S == "shuffle"
            ? (open ? std::vector<std::string>{"stardust", "liquid", "portal"} : std::vector<std::string>{"burn", "scatter"})
            : splitAny(S, "|");
        if (names.empty() || S.front() == '|' || S.back() == '|' || S.contains("||"))
            return std::nullopt;
        for (const auto& name : names) {
            const auto kind = drip::kindFromName(trim(name));
            if (open ? !drip::isOpenKind(kind) : !drip::isCloseKind(kind))
                return std::nullopt;
            if (std::ranges::none_of(selection.pool, [kind](const auto& w) { return w.kind == kind; }))
                selection.pool.push_back({kind, 1.F});
        }
        return selection;
    }

    drip::Kind pickEffect(const std::vector<SWeighted>& pool, drip::Kind previous, double roll) {
        if (pool.empty())
            return drip::Kind::NONE;
        double total = 0;
        for (const auto& w : pool)
            if (w.kind != previous)
                total += w.weight;
        if (total == 0)
            return pool.front().kind;
        double remaining = roll * total;
        auto last = pool.front().kind;
        for (const auto& w : pool) {
            if (w.kind == previous)
                continue;
            last = w.kind;
            if (remaining < w.weight)
                break;
            remaining -= w.weight;
        }
        return last;
    }

    std::vector<SAppRule> parseRules(const std::string& src, std::string& err) {
        std::vector<SAppRule> out;
        int                   idx = 0;
        for (const auto& raw : splitAny(src, ";\n")) {
            const std::string PART = trim(raw);
            idx++;
            if (PART.empty() || PART.starts_with("#"))
                continue;
            const auto ARROW = PART.find("=>");
            if (ARROW == std::string::npos) {
                err += std::format("rule {} \"{}\": missing \"=>\"\n", idx, PART);
                continue;
            }
            SAppRule    r;
            std::string matcher = trim(PART.substr(0, ARROW));
            if (matcher.starts_with("class:"))
                r.classSrc = trim(matcher.substr(6));
            else if (matcher.starts_with("title:"))
                r.titleSrc = trim(matcher.substr(6));
            else
                r.classSrc = matcher;
            if (r.classSrc.empty() && r.titleSrc.empty()) {
                err += std::format("rule {}: empty matcher\n", idx);
                continue;
            }
            try {
                if (!r.classSrc.empty())
                    r.classRe = std::regex(r.classSrc, std::regex::ECMAScript | std::regex::optimize);
                if (!r.titleSrc.empty())
                    r.titleRe = std::regex(r.titleSrc, std::regex::ECMAScript | std::regex::optimize);
            } catch (const std::regex_error& e) {
                err += std::format("rule {}: bad regex \"{}\": {}\n", idx, r.classSrc.empty() ? r.titleSrc : r.classSrc, e.what());
                continue;
            }
            bool ok = true;
            for (auto tok : splitAny(PART.substr(ARROW + 2), " \t,")) {
                tok = lower(tok);
                const auto EQ  = tok.find('=');
                const auto KEY = EQ == std::string::npos ? tok : tok.substr(0, EQ);
                const auto VAL = EQ == std::string::npos ? std::string{} : tok.substr(EQ + 1);
                if (EQ == std::string::npos) {
                    if (KEY == "none" || KEY == "off") {
                        r.none = true;
                        continue;
                    }
                    const auto K = drip::kindFromName(KEY);
                    if (K == drip::Kind::NONE) {
                        err += std::format("rule {}: unknown effect \"{}\"\n", idx, KEY);
                        ok = false;
                        break;
                    }
                    (drip::isOpenKind(K) ? r.open : r.close) = SEffectSelection{.pool = {{K, 1.F}}};
                } else if (KEY == "open" || KEY == "close") {
                    auto selection = parseSelection(VAL, KEY == "open");
                    if (!selection) {
                        err += std::format("rule {}: \"{}\" is not an {} effect\n", idx, VAL, KEY);
                        ok = false;
                        break;
                    }
                    (KEY == "open" ? r.open : r.close) = std::move(selection);
                } else if (KEY == "duration" || KEY == "open_duration" || KEY == "close_duration") {
                    float s = 0;
                    if (!parseSeconds(VAL, s)) {
                        err += std::format("rule {}: bad duration \"{}\"\n", idx, VAL);
                        ok = false;
                        break;
                    }
                    if (KEY != "close_duration")
                        r.openDuration = s;
                    if (KEY != "open_duration")
                        r.closeDuration = s;
                } else {
                    err += std::format("rule {}: unknown setting \"{}\"\n", idx, KEY);
                    ok = false;
                    break;
                }
            }
            if (ok)
                out.push_back(std::move(r));
        }
        return out;
    }

    std::vector<SWeighted> parseWeights(const std::string& src, bool open, std::string& err) {
        std::vector<SWeighted> out;
        for (auto tok : splitAny(src, " \t,;")) {
            tok              = lower(tok);
            const auto COLON = tok.find(':');
            const auto NAME  = COLON == std::string::npos ? tok : tok.substr(0, COLON);
            float      w     = 1.F;
            if (COLON != std::string::npos) {
                char* end = nullptr;
                w         = std::strtof(tok.c_str() + COLON + 1, &end);
                if (!std::isfinite(w) || w < 0.F) {
                    err += std::format("bad weight in \"{}\"\n", tok);
                    continue;
                }
            }
            const auto K = drip::kindFromName(NAME);
            if (K == drip::Kind::NONE || (open ? !drip::isOpenKind(K) : !drip::isCloseKind(K))) {
                err += std::format("\"{}\" is not an {} effect\n", NAME, open ? "open" : "close");
                continue;
            }
            if (w > 0.F)
                out.push_back({K, w});
        }
        return out;
    }

        std::vector<SWeighted> randomPool(const std::string& src, const std::string& fallbackSrc, bool open, bool optIn, std::string& err) {
            auto list = parseWeights(src.empty() ? fallbackSrc : src, open, err);
            if (!optIn)
                std::erase_if(list, [](const SWeighted& w) { return drip::isGlitchKind(w.kind); });
            if (list.empty()) {
                std::string e2;
                list = parseWeights(fallbackSrc, open, e2);
                std::erase_if(list, [](const SWeighted& w) { return drip::isGlitchKind(w.kind); });
            }
            return list;
        }

        const SAppRule* matchRule(const std::vector<SAppRule>& list, const std::string& windowClass, const std::string& windowTitle) {
            for (const auto& r : list) {
                try {
                    if (!r.classSrc.empty() && !std::regex_search(windowClass, r.classRe))
                        continue;
                    if (!r.titleSrc.empty() && !std::regex_search(windowTitle, r.titleRe))
                        continue;
                } catch (...) { continue; }
                return &r;
            }
            return nullptr;
        }
    }
}
