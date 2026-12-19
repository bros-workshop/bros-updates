#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <optional>
#include <tuple>

namespace bruddy {
constexpr int columns = 16;
constexpr int rows = 9;

// Input identity never enters the map. The controller queries this only
// while reserving or displaying a line.
constexpr bool speechInputClear(double secondsSinceKey, bool buttonHeld) {
    return secondsSinceKey >= 10.0 && !buttonHeld;
}

struct Point {
    double x, y;
    bool operator==(const Point&) const = default;
};

struct Observation {
    uint8_t luminance, detail, horizontal, vertical;
};
static_assert(sizeof(Observation) == 4);
using Grid = std::array<Observation, columns * rows>;

// A final RGBA row packs 32 contrast bands from each outside margin.
constexpr int marginBands = columns * 2;
using Margins = std::array<uint8_t, 2 * marginBands>;
// Narrow margins on scaled screens need half the old cell width. A band
// is still an occupancy/edge code, never color or window content.
constexpr int lanes = 64, bands = 192, pitch = 8;
using Interior = std::array<uint8_t, lanes * bands>;
struct Sample {
    Grid cells;
    Margins margins;
    Interior interior;
};
static_assert(sizeof(Sample) == columns*(rows+1)*4+sizeof(Interior));

struct Scene {
    double width, height, actor;
    std::optional<Point> pointer, caret;
    bool workspace = false;
};

// Bounds are in logical window coordinates. Include the entire painted
// tile, the feet below a support, and both ends of a trip.
struct Footprint {
    double left, top, right, bottom;

    bool touches(double x1, double y1, double x2, double y2) const {
        return left<x2 && x1<right && top<y2 && y1<bottom;
    }

    static Footprint trip(Point from, Point to, double r) {
        return {std::min(from.x,to.x)-.75*r, std::min(from.y,to.y)-1.42*r,
                std::max(from.x,to.x)+.75*r, std::max(from.y,to.y)+.36*r};
    }

    // A scaled client can repaint its entire buffer just to blink a caret.
    // Compare anonymous band codes only where a drawing could be in the way.
    bool changed(const Interior& before, const Interior& after, const Scene& scene) const {
        if (scene.width <= 0 || scene.height <= 0 || bottom > bands*pitch)
            return true;
        const int x0 = std::clamp(int(std::floor(left*lanes/scene.width)), 0, lanes);
        const int x1 = std::clamp(int(std::ceil(right*lanes/scene.width)), 0, lanes);
        const int y0 = std::clamp(int(std::floor(top/pitch)), 0, bands);
        const int y1 = std::clamp(int(std::ceil(std::min(bottom,scene.height)/pitch)), 0, bands);
        if (x0 >= x1 || y0 >= y1) return true;
        for (int y = y0; y < y1; ++y)
            for (int x = x0; x < x1; ++x)
                if (before[y*lanes+x] != after[y*lanes+x]) return true;
        return false;
    }
};

// Window-local contact at the bezel, centered vertically on the face.
// Keep a safe grip while the pointer moves. Prefer the calmer side on entry.
inline std::optional<Point> sideSpot(const Margins& margins, const Scene& scene,
                                     bool left, bool right, std::optional<Point> held) {
    const double step = scene.height/marginBands;
    const double pad = scene.actor*.56;
    std::optional<Point> best;
    double minimum = 300;
    for (int side : {1, 0}) {
        if (!(side ? right : left)) continue;
        const double x = side ? scene.width : 0;
        for (int n = 1; n < marginBands; ++n) {
            const double y = n*step;
            if (y-pad < scene.height*.10 || y+pad > scene.height*.75)
                continue;
            if (scene.caret && std::abs(scene.caret->y-y) < scene.actor*1.25)
                continue;
            if (scene.pointer) {
                // Distance to the visible rectangle, including a scrollbar at its edge.
                const double dx = std::max(0., std::abs(scene.pointer->x-x)-scene.actor*2/3);
                const double dy = std::max(0., std::abs(scene.pointer->y-y)-scene.actor/2);
                if (dx*dx+dy*dy < scene.actor*scene.actor) continue;
            }
            const auto start = margins.begin()+side*marginBands;
            const int contrast = *std::max_element(start+int((y-pad)/step), start+int(std::ceil((y+pad)/step)));
            // A border or scrollbar can raise every band above the quiet
            // threshold. Choose the calmest valid one. Damage invalidates a
            // band with 255 until the compositor measures it again.
            if (contrast == 255 || (scene.workspace && contrast >= 24)) continue;
            const Point spot{x, y};
            if (held == spot && contrast < 24) return spot;
            // A nearby grip can put him back in the path of the same sweep.
            const double separation = held && held != spot ? std::hypot(x-held->x, y-held->y) : scene.height;
            const double cost = contrast + std::abs(.46-y/scene.height) +
                                std::max(0., 2.-separation/scene.actor);
            if (cost < minimum) {
                best = spot;
                minimum = cost;
            }
        }
    }
    return best;
}

struct Camp {
    Point point;
    bool walkHere;
};

class WorldMap {
  public:
    void clear() {
        current.reset();
        vacated.reset();
        grid.fill({});
        movement.fill(0);
        observed = false;
    }

    void update(const Grid& next, double now) {
        if (observed) {
            for (size_t i = 0; i < next.size(); ++i) {
                if (std::abs(int(next[i].luminance)-int(grid[i].luminance)) >= 18 ||
                    std::abs(int(next[i].detail)-int(grid[i].detail)) >= 22)
                    movement[i] = now + 1.2;
            }
        }
        grid = next;
        observed = true;
    }

    bool ready() const { return observed; }

    bool changed(const Footprint& tile, const Interior& before, const Sample& after, const Scene& scene) const {
        if (!observed || tile.changed(before, after.interior, scene)) return true;
        // A flat panel can replace an equally flat patch without leaving an
        // edge. Look at coarse cells centered under the drawing as well.
        for (int y = 0; y < rows; ++y)
            for (int x = 0; x < columns; ++x) {
                const double cx = (x+.5)*scene.width/columns, cy = (y+.5)*scene.height/rows;
                if (cx < tile.left || cx >= tile.right || cy < tile.top || cy >= tile.bottom) continue;
                const auto i = y*columns+x;
                if (std::abs(int(after.cells[i].luminance)-int(grid[i].luminance)) >= 18 ||
                    std::abs(int(after.cells[i].detail)-int(grid[i].detail)) >= 22) return true;
            }
        return false;
    }

    void disturbed(const Scene& scene, Point point, double now) {
        const auto x = std::clamp(int(point.x/scene.width*columns), 0, columns-1);
        const auto y = std::clamp(int(point.y/scene.height*rows), 0, rows-1);
        movement[y*columns+x] = now+1.2;
        vacated = point;
        avoidUntil = now+5;
    }

    std::optional<Camp> place(const Scene& scene, double now, double visitHeights = 0,
                              double* waitUntil = nullptr) {
        if (waitUntil) *waitUntil = 0;
        if (!observed)
            return {};
        auto risk = [&](Point point) { return score(scene, point, now); };
        const bool safe = current && risk(*current) < 1;
        if (safe && !visitHeights)
            return Camp{*current, walkHere};

        std::optional<Point> best;
        double minimum = 1;
        double earliest = 0;
        // Pin the outside choices to the body, not to a percentage of the
        // pane. A split can be too narrow for either old percentage to fit.
        const double inset = (std::ceil(scene.actor*.75)+6)/scene.width;
        const double underShelf = (std::ceil(scene.actor*1.42)+6)/scene.height;
        for (double depth : {1-8/scene.height, .96, .84, .72, .47, .42, .36, underShelf}) {
            for (double side : {1-inset, inset, .94, .93, .91, .09, .89, .11, .82, .18, .73, .27, .64, .36, .55, .45}) {
                const Point point{scene.width*side, scene.height*depth};
                if (visitHeights && safe && (point == *current || std::abs(point.y-current->y) > 2 ||
                                            std::abs(point.x-current->x) > visitHeights*scene.actor))
                    continue;
                const double travel = current ? std::hypot(current->x-point.x, current->y-point.y)/scene.width : 0;
                const bool recent = vacated && now < avoidUntil &&
                                    std::hypot(vacated->x-point.x, vacated->y-point.y) < scene.actor*1.5;
                // A closing panel may have revealed a full-height seat. Wait
                // for that spot's own cells to settle before trying a lean.
                double ready = now;
                const double cost = score(scene, point, now, scene.workspace && waitUntil ? &ready : nullptr) +
                                    (1-depth)*.22 + std::min(side, 1-side)*.28 +
                                    .38*travel + (recent ? .45 : 0);
                if (ready > now) {
                    if (cost < 1 && (!earliest || ready < earliest)) earliest = ready;
                    continue;
                }
                if (cost < minimum) {
                    minimum = cost;
                    best = point;
                }
            }
        }
        const double stepLimit = (visitHeights ? visitHeights : 2.1)*scene.actor;
        walkHere = safe && best && std::abs(best->y-current->y) < 2 &&
                   std::abs(best->x-current->x) <= stepLimit;
        if (walkHere) {
            for (double fraction : {.2, .4, .6, .8, 1.0}) {
                Point step{current->x + (best->x-current->x)*fraction, best->y};
                if (risk(step) >= 1) {
                    walkHere = false;
                    break;
                }
            }
        }
        if (visitHeights && safe && !walkHere)
            return Camp{*current, false};
        current = best;
        if (!best && waitUntil) *waitUntil = earliest;
        return best ? std::optional(Camp{*best, walkHere}) : std::nullopt;
    }

    bool busy(size_t i, double now) const {
        const auto& cell = grid[i];
        // A dim input field can differ from the app by only a few shades.
        // Give controls along the bottom rim more clearance than page detail.
        const int threshold = i/columns == rows-1 ? 7 : 14;
        return movement[i] > now || cell.detail >= threshold || cell.horizontal >= 18 || cell.vertical >= 22;
    }

  private:
    double score(const Scene& scene, Point point, double now, double* ready = nullptr) const {
        const double reach = scene.actor*.75;
        const double west = point.x-reach, east = point.x+reach;
        const double north = point.y-scene.actor*1.42;
        if (west < 5 || east > scene.width-5 || north < 5 || point.y > scene.height-5)
            return 2;
        // Empty space inside a chat message can be as quiet as a margin.
        // Only a measured column, ledge or room may leave the outer inset.
        if (scene.workspace) {
            if (north < scene.height*.10 || point.y+3 > scene.height*.75) return 2;
            if (west > 7 && east < scene.width-7) return 2;
        }
        // Treat the entire line being edited as occupied, including where
        // the next words will appear.
        if (scene.caret && scene.caret->y >= north-reach && scene.caret->y <= point.y+reach)
            return 2;
        const auto& mouse = scene.pointer;
        if (mouse && mouse->x > west-reach && mouse->x < east+reach &&
            mouse->y > north-reach && mouse->y < point.y+reach)
            return 2;
        const auto c = [&](double x) { return std::clamp(int(x/scene.width*columns), 0, columns-1); };
        const auto r = [&](double y) { return std::clamp(int(y/scene.height*rows), 0, rows-1); };
        double detail = 0;
        int count = 0;
        for (int y = r(north); y <= r(point.y); ++y) {
            for (int x = c(west); x <= c(east); ++x) {
                const auto i = y*columns+x;
                if (ready) *ready = std::max(*ready, movement[i]);
                if (busy(i, ready ? *ready : now))
                    return 2;
                detail += grid[i].detail;
                ++count;
            }
        }
        return detail/(255*count);
    }

    Grid grid{};
    std::array<double, columns * rows> movement{};
    std::optional<Point> current, vacated;
    double avoidUntil = 0;
    bool observed = false, walkHere = false;
};
}
