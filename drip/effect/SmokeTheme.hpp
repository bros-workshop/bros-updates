#pragma once

#include <array>
#include <charconv>
#include <string_view>

namespace drip {

struct SmokeTheme {
    using Color = std::array<float, 3>;

    Color muted = {139.f / 255.f, 147.f / 255.f, 167.f / 255.f};
    Color surface = {22.f / 255.f, 26.f / 255.f, 34.f / 255.f};
    Color accent = {56.f / 255.f, 217.f / 255.f, 222.f / 255.f};

    [[gnu::visibility("hidden")]] static bool parse(std::string_view text, SmokeTheme& theme) {
        SmokeTheme parsed;
        for (auto* color : {&parsed.muted, &parsed.surface, &parsed.accent}) {
            const auto start = text.find_first_not_of(" \t");
            if (start == text.npos || text.size() - start < 7 || text[start] != '#')
                return false;
            const char* hex = text.data() + start + 1;
            const char* next = hex + 6;
            unsigned int rgb = 0;
            const auto result = std::from_chars(hex, next, rgb, 16);
            if (result.ec != std::errc{} || result.ptr != next)
                return false;
            if (text.size() > start + 7 && *next != ' ' && *next != '\t')
                return false;
            *color = {float((rgb >> 16) & 255u) / 255.f, float((rgb >> 8) & 255u) / 255.f, float(rgb & 255u) / 255.f};
            text.remove_prefix(size_t(next - text.data()));
        }
        if (text.find_first_not_of(" \t") != text.npos)
            return false;
        theme = parsed;
        return true;
    }
};

} // namespace drip
