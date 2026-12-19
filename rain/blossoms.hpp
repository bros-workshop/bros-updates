// SPDX-License-Identifier: MIT
#pragma once
#include "scene.hpp"
#include <cairo.h>

struct BlossomScene {
    struct Petal {
        double x, y, speed, size, phase, spin, sway, depth, launch, landing;
    };

    int w, h;
    double elapsed = 0;
    std::vector<Petal> petals;
    std::vector<Rect> current;

    BlossomScene(int width, int height, unsigned seed, bool garden) : w(width), h(height) {
        std::mt19937 rng(seed);
        auto unit = [&] { return std::generate_canonical<double, 24>(rng); };
        const int count = std::clamp(int(double(w) / h * 14), 12, 42);
        for (int i = 0; i < count; ++i) {
            double depth = i % 7 == 0 ? .84 + .16 * unit() : .10 + .52 * unit();
            double x = i % 6 == 0 ? .08 + .54 * unit() : .50 + .46 * unit();
            double launch = -.02, landing = 0.0;
            if (garden) {
                // Positions follow the blossom banks above the pond and the right shore.
                constexpr double banks[][4] = {
                    {.51, .63, .27, .36}, {.55, .65, .34, .39}, {.57, .75, .07, .12},
                    {.79, .91, .16, .26}, {.88, 1.02, .38, .46},
                };
                const auto &bank = banks[i % 5];
                x = bank[0] + (bank[1] - bank[0]) * unit();
                launch = bank[2] + (bank[3] - bank[2]) * unit();
                if (i % 5 == 1)
                    landing = .81 + .13 * unit();  // Only the low bank above the pond.
            }
            double speed = .024 + .039 * depth + .021 * unit();
            petals.push_back({x, unit(), speed, .0033 + (.014 + .009 * unit()) * depth,
                              6.2831853 * unit(), 1.08 + 2.95 * unit(), .43 + 1.31 * unit(), depth, launch, landing});
        }
    }

    void step(double dt) { elapsed += std::clamp(dt, 0.0, 0.16); }

    std::vector<Rect> paint(uint32_t *pixels, std::vector<Rect> &bufferRects,
                            const std::vector<Rect> &presented, bool fresh, int alpha) {
        if (fresh)
            std::fill_n(pixels, size_t(w) * h, 0);
        else
            for (const auto &rect : bufferRects)
                for (int y = rect.y; y < rect.y + rect.h; ++y)
                    std::fill_n(pixels + y*w + rect.x, rect.w, 0);
        auto surface = cairo_image_surface_create_for_data(reinterpret_cast<unsigned char *>(pixels),
                                                          CAIRO_FORMAT_ARGB32, w, h, w * 4);
        auto ctx = cairo_create(surface);
        current.clear();
        for (const auto &p : petals) {
            const double flight = std::fmod(p.y + elapsed * p.speed, 1.0);
            constexpr double landing_phase = .87;
            const bool lands = p.landing > 0;
            const double descent = lands ? std::min(1.0, flight / landing_phase) : flight;
            const double float_age = lands ? std::max(0.0, (flight - landing_phase) / p.speed) : 0.0;
            const double air_time = elapsed - float_age;
            const double turn = air_time * p.spin + p.phase;
            const double floor = lands ? p.landing : p.depth > .85 ? 1.02 : .86;
            const double y = (p.launch + descent * (floor - p.launch)) * h;
            const double gust = (.025 + .042 * p.depth) * sin(air_time * .85) + .011 * sin(air_time * 1.73);
            const double drift = (.023 + .038 * p.depth) * sin(air_time * p.sway + p.phase);
            const double flutter = .011 * sin(turn) * (.4 + p.depth);
            const double x = p.x * w + h * (gust + drift + flutter - (p.launch > 0.0 ? .124 : .050) * descent
                                            + .002 * float_age);
            const double r = std::max(2.0, p.size * h);
            constexpr double ripple_seconds = .72;
            const bool rippling = float_age > 0 && float_age < ripple_seconds;
            const double progress = rippling ? float_age / ripple_seconds : 0.0;
            const double ripple_width = r * (.68 + 1.80 * progress);
            const double stroke = std::max(1.1, r * .105);
            // All control points fit inside (0.66 * .83, 1.178 * 1.08) radii.
            // Rotation preserves their distance (< 1.39 r). Include antialiasing
            // and the outer ripple stroke, even for the smallest petals.
            const double petal = 1.39 * r + 1;
            const double bounds_x = rippling ? std::max(petal, ripple_width + stroke + 1) : petal;
            const double bounds_y = rippling ? std::max(petal, r * (.17 + .48 * progress) + stroke + 1) : petal;
            int x0 = std::max(0, int(std::floor(x - bounds_x))), y0 = std::max(0, int(std::floor(y - bounds_y)));
            int x1 = std::min(w, int(std::ceil(x + bounds_x))), y1 = std::min(h, int(std::ceil(y + bounds_y)));
            if (x1 <= x0 || y1 <= y0)
                continue;
            current.push_back({x0, y0, x1-x0, y1-y0});
            cairo_save(ctx);
            cairo_translate(ctx, x, y);
            if (rippling) {
                const double pi = std::acos(-1.0);
                cairo_save(ctx);
                cairo_scale(ctx, ripple_width, r * (.17 + .48 * progress));
                cairo_arc(ctx, 0, 0, 1, 0, 2 * pi);
                cairo_restore(ctx);
                // A faint outer stroke softens the glint on dark water.
                const double light = sin(progress * pi) * (1 - .32 * progress) * alpha / 255.0;
                cairo_set_line_width(ctx, stroke * 2.0);
                cairo_set_source_rgba(ctx, 1, .76, .88, .105 * light);
                cairo_stroke_preserve(ctx);
                cairo_set_line_width(ctx, stroke);
                cairo_set_source_rgba(ctx, 1, .76, .88, .39 * light);
                cairo_stroke(ctx);
            }
            const double settling = std::clamp(float_age * 3.4, 0.0, 1.0);
            const double air_tilt = .84 * sin(turn*.67+p.phase) - .66 + .28 * sin(p.phase);
            const double water_tilt = -1.39 + .19 * sin(p.phase);
            cairo_rotate(ctx, air_tilt * (1-settling) + water_tilt * settling);

            const double facing = cos(turn);
            const double face_width = .065 + .935 * std::pow(std::abs(facing), 1.12);
            // Rest on a diagonal and keep the same elongated petal shape.
            const double width = face_width * (1-settling) + .49 * settling;
            cairo_scale(ctx, r * .83 * width, r * (1.08 - .32*settling));
            const double nick = r * face_width >= 9 ? .020 * face_width * (1-settling) : 0.0;
            // A broad oval tapering to its attachment. The wide end has one shallow nick.
            cairo_move_to(ctx, -.18, 1.15);
            cairo_curve_to(ctx, -.45, .78, -.65, .38, -.65, -.12);
            cairo_curve_to(ctx, -.66, -.74, -.48, -1.14, -.10, -1.16);
            if (nick > 0) {
                cairo_curve_to(ctx, -.02, -1.166, .03, -1.178, .086, -1.171);
                cairo_line_to(ctx, .124, -1.169 + nick);
                cairo_curve_to(ctx, .145, -1.164, .18, -1.168, .220, -1.161);
            }
            cairo_curve_to(ctx, .52, -1.12, .75, -.62, .66, -.18);
            cairo_curve_to(ctx, .60, .28, .25, .84, -.18, 1.15);
            cairo_close_path(ctx);
            double opacity = alpha / 255.0 * (.48 + .39 * p.depth);
            opacity *= std::clamp(flight * 14.0,0.0,1.0) * std::clamp((1-flight) * (lands ? 17.0 : 7.0),0.0,1.0);
            double rose = .5 + .5 * sin(p.phase * 3.11);
            auto shading = cairo_pattern_create_linear(-.16,1.02,.08,-.95);
            cairo_pattern_add_color_stop_rgba(shading,0,.88 + .09*rose,.37 + .25*rose,.60 + .18*rose,opacity);
            cairo_pattern_add_color_stop_rgba(shading,.83,.97 + .02*rose,.61 + .25*rose,.75 + .14*rose,opacity);
            cairo_set_source(ctx,shading);
            cairo_fill(ctx);
            cairo_pattern_destroy(shading);
            cairo_restore(ctx);
        }
        cairo_destroy(ctx);
        cairo_surface_flush(surface);
        cairo_surface_destroy(surface);
        bufferRects = current;
        auto damage = presented;
        damage.insert(damage.end(), current.begin(), current.end());
        return damage;
    }
};
