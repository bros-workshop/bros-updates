#pragma once
// Draws Little Bro once, in front of the turning cube, and tells his worker what the cube is doing. The motion is all
// in world-ride.hpp; this file has the surface, the GL and the wire. Nothing here runs while the cube is still.

#include "world-ride.hpp"
#include "world-view.hpp"
#include "../../kickflip/plugin/gl_state.hpp"
#include "../../core/lib/gl_program.h"

#include <hyprland/src/managers/SessionLockManager.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/render/Texture.hpp>
#include <hyprland/src/render/pass/PassElement.hpp>

// Hidden like the Kickflip types it is made of.
#pragma GCC visibility push(hidden)

namespace bruddy {

// One picture on a bent sheet: flat shoes, and everything above them tipped by the lean or laid round the corner.
struct RidePicture {
    static constexpr int rows = 12;
    struct Vertex { float x, y, u, v, px; };
    std::vector<Vertex> strip;
    SP<Render::ITexture> texture;
    float edge = 0;
    int side = 0;
};

class RideBrush {
  public:
    bool ready() {
        if (program || failed) return program;
        constexpr auto vertex = R"(#version 300 es
            layout(location = 0) in vec4 place;
            layout(location = 1) in float across;
            uniform mat3 glass;
            out vec2 uv;
            out float px;
            void main() {
                uv = place.zw;
                px = across;
                gl_Position = vec4((glass*vec3(place.xy, 1.0)).xy, 0.0, 1.0);
            })";
        constexpr auto fragment = R"(#version 300 es
            precision highp float;
            uniform sampler2D picture;
            uniform vec2 corner;
            in vec2 uv;
            in float px;
            out vec4 color;
            void main() {
                float shown = corner.y == 0.0 ? 1.0 : clamp((corner.x-px)*corner.y+0.5, 0.0, 1.0);
                color = texture(picture, uv)*shown;
            })";
        char log[512]{};
        program = bros_link_program(vertex, fragment, nullptr, log, sizeof log);
        failed = !program;
        if (!program) return false;
        glGenVertexArrays(1, &vao);
        glGenBuffers(1, &vbo);
        return true;
    }

    void close() {
        if (program) glDeleteProgram(std::exchange(program, 0));
        glDeleteVertexArrays(1, &vao);
        glDeleteBuffers(1, &vbo);
        vao = vbo = 0;
        failed = false;
    }

    void draw(const RidePicture& picture, const std::array<float, 9>& glass) {
        kickflip::CGLStateGuard before;
        if (!ready()) return;
        kickflip::CGLStateGuard::prepareForEffect();
        glDisable(GL_SCISSOR_TEST);
        glEnable(GL_BLEND);
        glBlendEquation(GL_FUNC_ADD);
        glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
        glUseProgram(program);
        glUniformMatrix3fv(glGetUniformLocation(program, "glass"), 1, GL_TRUE, glass.data());
        glUniform2f(glGetUniformLocation(program, "corner"), picture.edge, float(picture.side));
        glUniform1i(glGetUniformLocation(program, "picture"), 0);
        glBindTexture(GL_TEXTURE_2D, picture.texture->m_texID);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
        glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
        glBindVertexArray(vao);
        glBindBuffer(GL_ARRAY_BUFFER, vbo);
        glBufferData(GL_ARRAY_BUFFER, GLsizeiptr(picture.strip.size()*sizeof picture.strip[0]), picture.strip.data(), GL_STREAM_DRAW);
        constexpr auto stride = sizeof(RidePicture::Vertex);
        glEnableVertexAttribArray(0);
        glVertexAttribPointer(0, 4, GL_FLOAT, GL_FALSE, stride, nullptr);
        glEnableVertexAttribArray(1);
        glVertexAttribPointer(1, 1, GL_FLOAT, GL_FALSE, stride, reinterpret_cast<void*>(4*sizeof(float)));
        glDrawArrays(GL_TRIANGLE_STRIP, 0, GLsizei(picture.strip.size()));
    }

  private:
    GLuint program = 0, vao = 0, vbo = 0;
    bool failed = false;
};

class Rider {
    using CustomEvent = Event::CEventBus::CCustomEvent;

    class Element : public IPassElement {
      public:
        Element(Rider& rider, RidePicture&& picture, std::array<float, 9> glass) : rider(rider), picture(std::move(picture)), glass(glass) {}
        std::vector<UP<IPassElement>> draw(Render::CRenderContext&) override {
            rider.brush.draw(picture, glass);
            return {};
        }
        bool needsLiveBlur(Render::CRenderContext&) override { return false; }
        bool needsPrecomputeBlur(Render::CRenderContext&) override { return false; }
        bool undiscardable(Render::CRenderContext&) override { return true; }
        const char* passName() override { return "BruddyRideElement"; }
        ePassElementType type() override { return EK_CUSTOM; }

      private:
        Rider& rider;
        RidePicture picture;
        std::array<float, 9> glass;
    };

  public:
    void start() {
        auto& events = Event::bus()->m_events;
        added = events.pluginEventAdded.listen([this](const SP<CustomEvent>& event) { listen(event); });
        if (const auto event = events.plugin.find(kickflip::turn::TURN_EVENT); event != events.plugin.end())
            listen(event->second);
    }

    void stop() {
        off();
        added.reset();
        turned.reset();
        if (Render::GL::g_pHyprOpenGL) {
            Render::GL::g_pHyprOpenGL->makeEGLCurrent();
            brush.close();
        }
    }

    void off() {
        if (fd >= 0) close(std::exchange(fd, -1));
        if (named) (void)Event::bus()->removePluginEvent(kickflip::turn::RIDER_EVENT);
        named.reset();
        ride = {};
        texture.reset();
        monitor.reset();
        elsewhere.clear();
    }

    // Sent by the worker:
    //   on TOKEN HEIGHT CALM     he is on screen; CALM 1 = reduced motion
    //   stand X Y TX TY          his shoes, and the corner of the tile they were drawn in: from now on he may lean
    //   land X Y TX TY           the same for the clear spot on the new face
    //   round X Y TX TY          the same for where he stands now that he is round the corner
    //   stay                     there is none, or he is busy: keep the picture he has and leave with the old face
    std::string command(const std::string& text) {
        std::istringstream in(text);
        std::string name, verb, extra;
        in >> name >> verb;
        const double now = seconds();
        if (verb == "off") {
            off();
            return "ok";
        }
        if (verb == "on") {
            std::string token;
            int height = 0, calm = 0;
            if (!(in >> token >> height >> calm) || (in >> extra) || height < 48 || height > 96)
                return "invalid Little Bro turn settings";
            if (fd < 0 || token != known) {
                off();
                fd = listener(token);
                if (fd < 0) return "Little Bro turn listener unavailable";
                known = token;
            }
            tall = height;
            ride.calm = calm;
            if (!named) {
                auto event = makeShared<CustomEvent>(kickflip::turn::RIDER_EVENT, std::vector<CustomEvent::eType>{});
                if (Event::bus()->addPluginEvent(event)) named = event;
                // The one small program is built (or read from the cache) now, not in the first frame of a turn.
                Render::GL::g_pHyprOpenGL->makeEGLCurrent();
                brush.ready();
            }
            return "ok";
        }
        if (fd < 0 || !ride.active()) return "no turn";
        if (verb == "stay") {
            frozen = true;
            ride.stay(seconds());
            return "ok";
        }
        Stance s;
        if (!(in >> s.x >> s.y >> s.left >> s.top) || (in >> extra) || !std::isfinite(s.x+s.y+s.left+s.top))
            return "invalid Little Bro turn spot";
        const auto mon = monitor.lock();
        if (!mon) return "no turn";
        if (verb == "stand") {
            stand = s;
            land.reset();
            ride.plant(now);
            return "ok";
        }
        if (verb == "round") {
            land = s;
            return "ok";
        }
        if (verb == "land") {
            if (!ride.land(pixels(mon, s), now)) return "late";
            land = s;
            return "ok";
        }
        return "invalid Little Bro turn command";
    }

    bool moving() const { return ride.moving(); }

    // His own surface came or went in the middle of a turn. The turn is the only thing moving him: no fade, and no
    // ghost of him left flat on the glass.
    void layer(const PHLLS& ls, bool opened) {
        if (!ride.active()) return;
        if (!opened) {
            ls->m_ruleApplicator->noanim().set(true, Desktop::Types::PRIORITY_SET_PROP);
            return;
        }
        ls->alpha()[Desktop::View::LS_ALPHA_FADE]->warp();
        ls->finishAnimation();
    }

    // The cube was drawn in this frame: put him in front of it.
    void frame(const Event::SRenderStageEvent& event) {
        if (event.stage != RENDER_LAST_MOMENT || !ride.active() || !event.context || event.monitor != monitor ||
            event.context->get().m_renderingCapture || (g_pSessionLockManager && g_pSessionLockManager->isSessionLocked()))
            return;
        auto& ctx = event.context->get();
        refresh(event.monitor);
        // Kickflip leaves his surface out, so nobody else tells it that its last picture was shown.
        if (const auto ls = surface(event.monitor)) ls->resource()->frame(Time::steadyNow());
        if (!texture || !texture->m_texID) return;
        const auto look = ride.look(seconds());
        if (!look.visible) return;
        const double scale = event.monitor->m_scale, s = look.shoes.scale*scale;
        const double flat = tall*.045, tip = std::sin(look.lean), up = std::cos(look.lean);
        RidePicture picture{.strip = {}, .texture = texture, .edge = float(look.edge), .side = look.side};
        // Row by row: across the sheet, and once more at its two ends to get back to the next row. Round the corner it
        // needs a column on the crease and some on either side.
        const auto row = [&](int i) {
            // from the top of the tile down to the shoes, then the rest in one row
            const double v = i == RidePicture::rows ? 1 : (pivot.y/tile.y)*i/(RidePicture::rows-1);
            const double high = pivot.y-v*tile.y, bent = std::max(0., high-flat);
            return std::array{v, look.shoes.x+s*(bent*tip-pivot.x), look.shoes.y-s*(std::min(high, flat)+bent*up)};
        };
        const auto vertex = [&](const std::array<double, 3>& at, double u) {
            const double x = at[1]+s*tile.x*u;
            const auto p = ride.drape({x, at[2]}, look);
            picture.strip.push_back({float(p.x), float(p.y), float(u), float(at[0]), float(x)});
        };
        const int half = look.fold > 0 ? 8 : 1;
        for (int i = 0; i < RidePicture::rows; ++i) {
            const auto above = row(i), below = row(i+1);
            const auto along = [&](const std::array<double, 3>& at, int j) {
                const double crease = look.fold > 0 ? std::clamp((look.crease-at[1])/(s*tile.x), 0., 1.) : .5;
                return j <= half ? crease*j/half : std::lerp(crease, 1., double(j-half)/half);
            };
            if (i) vertex(above, 0);
            for (int j = 0; j <= 2*half; ++j) {
                vertex(above, along(above, j));
                vertex(below, along(below, j));
            }
            vertex(below, 1);
        }
        const auto matrix = g_pHyprRenderer->projectBoxToTarget(ctx, CBox{0, 0, 1, 1}).getMatrix();
        std::array<float, 9> glass;
        std::copy_n(matrix.begin(), 9, glass.begin());
        Render::IHyprRenderer::addPassElement(ctx, makeUnique<Element>(*this, std::move(picture), glass));
    }

  private:
    // Shoes and the tile they were drawn in, in the desktop's own coordinates.
    struct Stance { double x = 0, y = 0, left = 0, top = 0; };

    static double seconds() {
        return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
    }

    static Ride::Point pixels(const PHLMONITOR& mon, const Stance& s) {
        return {(s.x-mon->m_position.x)*mon->m_scale, (s.y-mon->m_position.y)*mon->m_scale};
    }

    static PHLLS surface(const PHLMONITOR& mon) {
        for (const auto& layers : mon->m_layerSurfaceLayers)
            for (const auto& weak : layers)
                if (const auto ls = weak.lock(); ls && ls->mapped() && ls->m_namespace == kickflip::turn::RIDER_LAYER && ls->resource())
                    return ls;
        return nullptr;
    }

    // His newest picture, and where his shoes are in it. While his surface is between two outputs or planes the last
    // picture stays.
    void refresh(const PHLMONITOR& mon) {
        if (frozen) return;
        const auto ls = surface(mon);
        const auto next = ls ? ls->resource()->m_current.texture : nullptr;
        if (!next || !next->m_texID || ls->m_geometry.w < 1 || ls->m_geometry.h < 1) return;
        texture = next;
        tile = ls->m_geometry.size();
        const Vector2D at = ls->m_geometry.pos();   // on the whole desktop, like his shoes
        const auto away = [&](const Stance& s) { return std::hypot(s.left-at.x, s.top-at.y); };
        const auto& s = land && (!stand || away(*land) < away(*stand)) ? land : stand;
        pivot = s ? Vector2D{s->x-s->left, s->y-s->top} : Vector2D{tile.x/2, tile.y-3};
    }

    void listen(const SP<CustomEvent>& event) {
        if (event->m_name == kickflip::turn::TURN_EVENT)
            turned = event->m_event.listen([this](const std::vector<CustomEvent::ValidVariant>& args) { turn(args); });
    }

    void turn(const std::vector<CustomEvent::ValidVariant>& args) {
        STurn next;
        const auto* where = args.empty() ? nullptr : std::get_if<PHLMONITORREF>(&args.front());
        const auto mon = where ? where->lock() : nullptr;
        if (fd < 0 || !where || !kickflip::turn::unpack(args, next)) return;
        if (!mon) {
            // A turn can outlive its output. Only end our own lost ride.
            if (ride.active() && monitor.expired() && !next.is(kickflip::turn::TURNING))
                report(ride.frame(next, {}, seconds()));
            return;
        }
        const bool joins = elsewhere.joins(mon, next.is(kickflip::turn::TURNING), surface(mon) != nullptr);
        if (!ride.active()) {
            if (!joins) return;
            monitor = mon;
            monitorID = mon->m_id;
            stand.reset();
            land.reset();
            frozen = false;
            texture.reset();
            refresh(mon);
        } else if (monitor != mon)
            return;
        ride.size = tall*mon->m_scale;
        ride.unit = mon->m_scale;
        const Vector2D shoes = [&] {
            const auto ls = surface(mon);
            return ls ? (ls->m_geometry.pos()-mon->m_position+pivot)*mon->m_scale : Vector2D{};
        }();
        report(ride.frame(next, {shoes.x, shoes.y}, seconds()));
    }

    void report(const std::vector<std::string>& news) {
        for (const auto& line : news) {
            auto message = std::format("turn {} {}", monitorID, line);
            if (line.starts_with("go")) {
                message += std::format(" {:.4f} {:.4f} {}", ride.starts(), ride.ends(), ride.page());
                if (land) stand = std::exchange(land, std::nullopt);
            }
            send(fd, message.data(), message.size(), MSG_DONTWAIT | MSG_NOSIGNAL);
        }
        if (!ride.active()) {
            texture.reset();
            monitor.reset();
        }
    }

    Ride ride;
    RideBrush brush;
    PHLMONITORREF monitor;
    MONITORID monitorID = -1;
    SP<Render::ITexture> texture;
    Vector2D tile, pivot;
    std::optional<Stance> stand, land;
    std::string known;
    int fd = -1, tall = 72;
    bool frozen = false;
    Elsewhere<PHLMONITORREF> elsewhere;
    SP<CustomEvent> named;
    CHyprSignalListener added, turned;
};
}

#pragma GCC visibility pop
