// SPDX-License-Identifier: MIT
// The smallest living wallpaper, for the tests and as a start for a new one: a light where a window opened (warm) or
// closed (cool), and one that follows the pointer. At rest it draws nothing.
#pragma once
#include "../living.hpp"

struct ProbeScene : LivingScene {
    struct Light {
        double x, y, left;
        bool warm;
    };
    std::vector<Light> lights;
    double px = 0, py = 0, seen = 0, rest = 1;
    ProbeScene(int w, int h) : LivingScene(w, h) {}
    bool watchesPointer() const override { return true; }
    void pointer(double x, double y) override { px = x, py = y, seen = 1; }
    void window(bool opened, double x, double y, double width, double height) override {
        lights.push_back({x + width / 2, y + height / 2, 1, opened});
    }
    void covered() override { rest = 0; }
    double step(double dt, std::vector<Part> &parts) override {
        for (auto &l : lights)
            l.left -= dt;
        lights.erase(std::remove_if(lights.begin(), lights.end(), [&](const Light &l) { return l.left <= 0 || rest == 0; }), lights.end());
        seen = rest ? std::max(0., seen - dt) : 0;
        const int r = std::max(4, h / 12);
        for (const auto &l : lights)
            parts.push_back({{int(l.x) - r, int(l.y) - r, 2 * r + 2, 2 * r + 2}, uint64_t(l.left * 64) << 1 | l.warm});
        if (seen > 0)
            parts.push_back({{int(px) - r / 2, int(py) - r / 2, r + 2, r + 2}, uint64_t(seen * 64)});
        return parts.empty() ? NOTHING_DUE : 1 / 30.;
    }
    void paint(size_t part, Canvas &to) override {
        const int r = std::max(4, h / 12);
        if (part < lights.size()) {
            const auto &l = lights[part];
            const double k = std::floor(l.left * 64) / 64;
            to.light(int(l.x), int(l.y), r, l.warm ? k : .1 * k, .4 * k, l.warm ? .1 * k : k);
        } else
            to.light(int(px), int(py), r / 2, .5 * seen, .5 * seen, .5 * seen);
    }
};
