// SPDX-License-Identifier: MIT
// A living wallpaper: a Deck's own picture that answers what happens on the desktop. LIVING.md explains how to add one.
#pragma once
#include "scene.hpp"
#include <cairo.h>
#include <cmath>
#include <limits>
#include <memory>
#include <stdexcept>

constexpr double NOTHING_DUE = std::numeric_limits<double>::infinity();

inline Rect overlap(const Rect &a, const Rect &b) {
    int x = std::max(a.x, b.x), y = std::max(a.y, b.y);
    return {x, y, std::max(0, std::min(a.x + a.w, b.x + b.w) - x), std::max(0, std::min(a.y + a.h, b.y + b.h) - y)};
}

// Premultiplied pixels, as cairo keeps them.
struct Sprite {
    int w = 0, h = 0;
    std::vector<uint32_t> pixels;
    uint32_t at(int x, int y) const { return x < 0 || y < 0 || x >= w || y >= h ? 0 : pixels[size_t(y) * w + x]; }
};

// The part of a buffer a scene may draw on now. Everything stays inside `clip`.
struct Canvas {
    uint32_t *pixels;
    int w, h;
    Rect clip;

    // One premultiplied color. Light has color and no alpha (a = 0), so it only ever adds to the picture below.
    void blend(int x, int y, int a, int r, int g, int b) {
        uint32_t &d = pixels[size_t(y) * w + x];
        const int keep = 255 - a;
        auto part = [&](int shift, int c) { return uint32_t(std::min(255, c + int(d >> shift & 255) * keep / 255)) << shift; };
        d = part(24, a) | part(16, r) | part(8, g) | part(0, b);
    }
    // A sprite with its top-left corner at x, y (fractions of a pixel count), `opacity` 0 to 1.
    void sprite(const Sprite &s, double x, double y, double opacity = 1) {
        const int x0 = std::max(clip.x, int(std::floor(x))), x1 = std::min(clip.x + clip.w, int(std::ceil(x + s.w)));
        const int y0 = std::max(clip.y, int(std::floor(y))), y1 = std::min(clip.y + clip.h, int(std::ceil(y + s.h)));
        const double fx = std::floor(x) - x, fy = std::floor(y) - y;  // 0 to -1: how far into the texel to the left
        const int ix = int(std::floor(x)), iy = int(std::floor(y));
        const int u = std::lround(-fx * 256), v = std::lround(-fy * 256), o = std::lround(std::clamp(opacity, 0., 1.) * 256);
        const int k11 = (256 - u) * (256 - v), k01 = u * (256 - v), k10 = (256 - u) * v, k00 = u * v;
        for (int py = y0; py < y1; ++py)
            for (int px = x0; px < x1; ++px) {
                const int sx = px - ix, sy = py - iy;
                const uint32_t a = s.at(sx, sy), b = s.at(sx - 1, sy), c = s.at(sx, sy - 1), d = s.at(sx - 1, sy - 1);
                if (!(a | b | c | d))
                    continue;
                auto mix = [&](int shift) {
                    return int(((int64_t(a >> shift & 255) * k11 + int64_t(b >> shift & 255) * k01 +
                                 int64_t(c >> shift & 255) * k10 + int64_t(d >> shift & 255) * k00) * o + (1 << 23)) >> 24);
                };
                blend(px, py, mix(24), mix(16), mix(8), mix(0));
            }
    }
    // A soft round light, brightest in the middle and gone at `radius`.
    void light(double x, double y, double radius, double r, double g, double b) {
        const int x0 = std::max(clip.x, int(x - radius)), x1 = std::min(clip.x + clip.w, int(x + radius) + 1);
        const int y0 = std::max(clip.y, int(y - radius)), y1 = std::min(clip.y + clip.h, int(y + radius) + 1);
        for (int py = y0; py < y1; ++py)
            for (int px = x0; px < x1; ++px) {
                const double dx = px + .5 - x, dy = py + .5 - y, d = 1 - (dx * dx + dy * dy) / (radius * radius);
                if (d > 0)
                    blend(px, py, 0, int(r * d * d * 255 + .5), int(g * d * d * 255 + .5), int(b * d * d * 255 + .5));
            }
    }
};

// One thing a scene draws. While its box and `look` stay the same it is not painted, sent or composited again.
struct Part {
    Rect box;
    uint64_t look;
    bool operator==(const Part &o) const {
        return look == o.look && box.x == o.box.x && box.y == o.box.y && box.w == o.box.w && box.h == o.box.h;
    }
};

// A light a mouse effect has in the air right now (fx_lights in fluid/effects/slot.c): `glow` 0 to 1, and `soft` its radius
// when it is a glow and not a point (0).
struct AirLight {
    double x, y, glow, soft;
};

struct LivingScene {
    const int w, h;  // buffer pixels
    LivingScene(int width, int height) : w(width), h(height), artScale(std::max(width / 3840., height / 2160.)) {}
    virtual ~LivingScene() = default;

    // Move on by `dt` seconds, list what is on screen now, and say in how many seconds the next picture is due.
    // NOTHING_DUE sleeps until a window or the pointer does something. A scene at rest lists nothing: the still shows.
    virtual double step(double dt, std::vector<Part> &parts) = 0;
    // Draw one part. Its place is already clear. Parts are drawn in order, so later ones lie on top.
    virtual void paint(size_t part, Canvas &to) = 0;

    // A window opened or closed here (buffer pixels). It can reach past the edges of the picture.
    virtual void window(bool opened, double x, double y, double width, double height) { (void)opened, (void)x, (void)y, (void)width, (void)height; }
    // The pointer is there now. Only sent while it moves, and only to a scene that watches it.
    virtual void pointer(double x, double y) { (void)x, (void)y; }
    virtual bool watchesPointer() const { return false; }
    // What follows the pointer now ("sparkles", "plasma", "none"), for a picture that answers its own Deck's mouse effect.
    // Said before pointer(), about once a second while the pointer moves.
    virtual void trail(const std::string &effect) { (void)effect; }
    // Where the mouse effect's lights are, for a scene that mirrors them. Comes before each step, and once empty at the end.
    virtual void lights(const std::vector<AirLight> &now) { (void)now; }
    virtual bool watchesLights() const { return false; }
    // The sun in the picture, if there is one: its middle and radius. The Black hole mouse effect faces it and pulls at it.
    virtual bool sun(double &x, double &y, double &r) const { (void)x, (void)y, (void)r; return false; }
    // Windows are about to hide the picture. About a second is left to come to rest.
    virtual void covered() {}

    // From a spot on the 3840 x 2160 picture to the buffer. The desktop fills the screen and crops what is left over.
    const double artScale;
    double artX(double x) const { return (x - 1920) * artScale + w / 2.; }
    double artY(double y) const { return (y - 1080) * artScale + h / 2.; }

  protected:
    // A PNG drawn for the 3840 x 2160 picture, at this screen's size. `drawnAt` 2: a small file, drawn at half that size.
    Sprite load(const std::string &path, double drawnAt = 1) const {
        auto png = cairo_image_surface_create_from_png(path.c_str());
        if (cairo_surface_status(png) != CAIRO_STATUS_SUCCESS)
            throw std::runtime_error("cannot read " + path);
        const int pw = cairo_image_surface_get_width(png), ph = cairo_image_surface_get_height(png);
        Sprite s;
        s.w = std::max(1, int(std::lround(pw * artScale * drawnAt))), s.h = std::max(1, int(std::lround(ph * artScale * drawnAt)));
        s.pixels.assign(size_t(s.w) * s.h, 0);
        auto to = cairo_image_surface_create_for_data(reinterpret_cast<unsigned char *>(s.pixels.data()), CAIRO_FORMAT_ARGB32, s.w, s.h, s.w * 4);
        auto ctx = cairo_create(to);
        cairo_scale(ctx, double(s.w) / pw, double(s.h) / ph);
        cairo_set_source_surface(ctx, png, 0, 0);
        cairo_pattern_set_filter(cairo_get_source(ctx), CAIRO_FILTER_GOOD);
        cairo_paint(ctx);
        cairo_destroy(ctx);
        cairo_surface_flush(to);
        cairo_surface_destroy(to);
        cairo_surface_destroy(png);
        return s;
    }
};

struct LivingLook {
    std::string art;      // the folder with this scene's pictures: rain/scenes/NAME
    int panel = 1;        // which picture of the Deck's set is on this screen
    unsigned seed = 0;
    uint32_t accent = 0, fg = 0;
};

struct LivingKind {
    const char *name;
    double detail;        // buffer pixels per screen pixel: 1 for a picture with edges, .5 to .75 for soft light
    std::unique_ptr<LivingScene> (*make)(int w, int h, const LivingLook &look);
};

// Keeps two buffers and the screen in step with a scene, touching only what changed.
struct LivingPainter {
    std::unique_ptr<LivingScene> scene;
    std::vector<Part> now, shown;
    struct Held {
        bool fresh = true;
        std::vector<Part> parts;
    };

    double step(double dt) {
        now.clear();
        const double due = scene->step(dt, now);
        now.erase(std::remove_if(now.begin(), now.end(), [&](const Part &p) { return overlap(p.box, {0, 0, scene->w, scene->h}).w * overlap(p.box, {0, 0, scene->w, scene->h}).h == 0; }), now.end());
        return due;
    }
    bool changed() const { return now != shown; }

    std::vector<Rect> paint(uint32_t *pixels, Held &held) {
        const Rect all{0, 0, scene->w, scene->h};
        std::vector<Rect> repair = held.fresh ? std::vector<Rect>{all} : differing(held.parts, now);
        if (!held.fresh)
            joinRects(repair, 8);
        Canvas canvas{pixels, scene->w, scene->h, all};
        for (const auto &r : repair) {
            for (int y = r.y; y < r.y + r.h; ++y)
                std::fill_n(pixels + size_t(y) * scene->w + r.x, r.w, 0);
            for (size_t i = 0; i < now.size(); ++i) {
                canvas.clip = overlap(r, now[i].box);
                if (canvas.clip.w && canvas.clip.h)
                    scene->paint(i, canvas);
            }
        }
        held.fresh = false;
        held.parts = now;
        auto damage = differing(shown, now);
        joinRects(damage, 3);
        shown = now;
        return damage;
    }

  private:
    std::vector<Rect> differing(const std::vector<Part> &before, const std::vector<Part> &after) const {
        std::vector<Rect> out;
        auto lost = [&](const std::vector<Part> &from, const std::vector<Part> &in) {
            for (const auto &p : from)
                if (std::find(in.begin(), in.end(), p) == in.end())
                    if (auto r = overlap(p.box, {0, 0, scene->w, scene->h}); r.w && r.h)
                        out.push_back(r);
        };
        lost(before, after);
        lost(after, before);
        return out;
    }
};
