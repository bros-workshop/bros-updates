// showoff/plugin/main.cpp: the Show Off mixer. Loaded ONLY into the show's own stage compositor, never a session.
//
// The live show runs each deck in a nested compositor of its own; their windows sit on this (outer) stage. The mixer
// draws one of them over the whole monitor, and on a deck change runs the Prism wipe between the two: it samples
// both windows' current surface textures directly (already on the GPU: no capture, no copy), one full-screen
// shader pass, inside Hyprland's own frame. It hooks no functions.
//
//   hyprctl showoffmix show 0xADDR                         the window to show (address from `hyprctl clients`)
//   hyprctl showoffmix wipe 0xADDR START_MS [STRETCH K [fade=MS] RRGGBB...]   wipe to that window; START_MS is CLOCK_REALTIME ms.
//       fade=MS: the leaving window's picture also dissolves into the arriving one over MS formation-clock ms (for a
//       leaving deck that has been frozen: the eye reads one wipe, never a stopped picture)
//   hyprctl showoffmix dump PATH                           write the frame log (one "kind ms extra" line per event) and clear it
//   hyprctl showoffmix status | off
//
// The wipe is Top Shelf's Prism formation front scaled to the frame (film/prism_wipe.py is the same picture in
// numpy for offline cuts). Keep the two in step.
#include <hyprland/src/Compositor.hpp>
#include <hyprland/src/desktop/state/WindowState.hpp>
#include <hyprland/src/desktop/view/window/Window.hpp>
#include <hyprland/src/desktop/view/LayerSurface.hpp>
#include <hyprland/src/desktop/view/window/WindowMetadata.hpp>
#include <hyprland/src/event/EventBus.hpp>
#include <hyprland/src/ipc/s1/S1.hpp>
#include <hyprland/src/managers/SessionLockManager.hpp>
#include <hyprland/src/output/Monitor.hpp>
#include <hyprland/src/plugins/PluginAPI.hpp>
#include <hyprland/src/protocols/core/Compositor.hpp>
#include <hyprland/src/render/Renderer.hpp>
#include <hyprland/src/render/Texture.hpp>
#include <hyprland/src/state/MonitorState.hpp>
#include <hyprland/src/render/pass/PassElement.hpp>
#include <hyprland/src/render/pass/TexPassElement.hpp>

#include "safety.hpp"

#include <GLES3/gl32.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <memory>
#include <sstream>
#include <string>
#include <vector>

#pragma GCC visibility push(hidden)

namespace {
    HANDLE PHANDLE = nullptr;

    double realMs() {
        timespec ts;
        clock_gettime(CLOCK_REALTIME, &ts);
        return ts.tv_sec * 1000.0 + ts.tv_nsec / 1e6;
    }
    double monoMs() {
        timespec ts;
        clock_gettime(CLOCK_MONOTONIC, &ts);
        return ts.tv_sec * 1000.0 + ts.tv_nsec / 1e6;
    }

    // The wipe's fragment shader. Clock, diagonal coordinate and envelopes follow Qoopa's Prism toast
    // (qoopa/src/shell/notification/prism_timeline.cpp, Cruise profile); the light terms follow its glass shader
    // (qoopa/src/shell/render/programs/prism_glass_program.cpp), with distances scaled from a card to the frame.
    // A nested compositor's buffer may arrive as an external image, hence the sampler types.
    std::string fragment(bool extA, bool extB) {
        std::string s = "#version 300 es\n";
        if (extA || extB)
            s += "#extension GL_OES_EGL_image_external_essl3 : require\n";
        s += "precision highp float;\n";
        s += std::string("uniform ") + (extA ? "samplerExternalOES" : "sampler2D") + " a;\n";
        s += std::string("uniform ") + (extB ? "samplerExternalOES" : "sampler2D") + " b;\n";
        s += R"GLSL(
uniform float c;        // formation-clock ms
uniform float k;        // the toast shader's px distances, scaled to the frame
uniform float specN;
uniform float fade;     // 0..1: how far the leaving deck's picture has dissolved into the arriving one, under the wipe
uniform vec2 size;      // framebuffer px
uniform vec3 spec[8];   // the arriving deck's rainbow
in vec2 uv;
out vec4 fragColor;
const float PI = 3.14159265;
float hash(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
}
vec3 specAt(float x) {
    float n = max(specN, 2.0);
    float xf = clamp(x, 0.0, 1.0) * (n - 1.0);
    vec3 col = spec[0];
    for (int i = 1; i < 8; i++)
        if (float(i) < n) col = mix(col, spec[i], clamp(xf - float(i - 1), 0.0, 1.0));
    return col;
}
void main() {
    vec2 px = uv * size;
    float WH = size.x + size.y;
    float q = (px.x + px.y) / WH;
    float u = 1.0 - clamp((c - 60.0) / 500.0, 0.0, 1.0);
    float front = -0.04 + 1.10 * (1.0 - u * u * u);
    float db = (front - q) * WH;
    float dbp = max(db, 0.0);
    float formed = smoothstep(-1.5, 1.5, db);

    float split = exp(-dbp / (26.0 * k)) * step(0.0, db) * 0.85;
    vec2 d = vec2(2.2 * k) / size;
    vec3 nb = texture(b, uv).rgb;
    vec3 fringe = vec3(texture(b, uv - d).r, nb.g, texture(b, uv + d).b);
    vec3 inc = mix(nb, fringe, split);

    float rippleEnv = 3.0 * (1.0 - smoothstep(300.0, 900.0, c)) * smoothstep(60.0, 100.0, c);
    float wake = 0.30 * rippleEnv * exp(-dbp / (38.0 * k)) * smoothstep(0.0, 4.0 * k, db) * sin(dbp * 2.0 * PI / (11.0 * k));
    float cut = 0.11 * size.y;
    vec2 seedP = vec2(cut * 0.5);
    float sr = length(px - seedP);
    float rr = sr - max(front, 0.0) * WH * 0.62;
    float rings = 0.39 * rippleEnv * exp(-abs(rr) / (14.0 * k)) * sin(rr * 0.36 / k) * step(0.0, db);
    float rp = wake + rings;
    inc += 0.30 * rp * max(rp, 0.0) - 0.03 * max(-rp, 0.0);

    vec3 col = mix(mix(texture(a, uv).rgb, nb, fade), inc, formed);

    float scan = 1.0 - smoothstep(0.0, 750.0, c);
    float scanMod = 1.0 + (0.70 + 0.30 * (0.5 + 0.5 * cos(2.0 * PI * px.y / 4.0)) - 1.0) * 0.5 * scan;
    vec3 add = vec3(0.0);

    float amp = smoothstep(-0.04, 0.0, front) * (1.0 - smoothstep(0.90, 1.06, front));
    if (amp > 0.0) {
        vec3 line = vec3(exp(-abs(db - 1.8 * k) / (2.0 * k)), exp(-abs(db) / (2.0 * k)), exp(-abs(db + 1.8 * k) / (2.0 * k)));
        vec3 tint = specAt(q);
        line = line * 0.45 + (line.g * 0.4 + line.g * tint * 0.78) * 0.55;
        vec3 halo = exp(-abs(db) / (22.0 * k)) * tint * 0.30;
        add += (line * 1.05 + halo) * amp * scanMod;
        float cell = max(2.0, floor(2.0 * k + 0.5));
        float nuc = step(0.988, hash(floor(px / cell) + 17.0)) * exp(db / (5.0 * k)) * step(db, 0.0) * smoothstep(-14.0 * k, -2.0 * k, db);
        vec2 glint = fract(px / cell) - 0.5;    // round: at this size a bare cell shows as a square
        add += vec3(nuc) * exp(-dot(glint, glint) * 14.0) * amp * 1.6;
    }

    float e = c < 120.0 ? 1.0 - (1.0 - c / 120.0) * (1.0 - c / 120.0) : exp(-(c - 120.0) / 45.0);
    if (e > 0.004) {
        float ks = k * 1.6;
        vec2 r = px - seedP;
        float along = (r.x - r.y) * 0.70710678, across = (r.x + r.y) * 0.70710678;
        float rad = (1.8 + 3.6 * e) * ks;
        // A card's hard bright dot would be a white disc across a whole frame. It falls off softly instead.
        float core = exp(-sr * sr / (rad * rad * 0.20)) * smoothstep(0.0, 0.25, e);
        float halo = exp(-sr / ((5.0 + 17.0 * e) * ks)) * 0.85 * e;
        float rays = (exp(-abs(across) / (0.9 * ks)) * exp(-abs(along) / ((10.0 + 34.0 * e) * ks)) * 0.9
                    + exp(-abs(along) / (0.9 * ks)) * exp(-abs(across) / ((6.0 + 16.0 * e) * ks)) * 0.40) * e;
        add += (core * 1.4 * e + halo + rays) * vec3(0.96, 0.98, 1.0) * scanMod;
    }

    if (c >= 420.0 && c < 780.0) {
        float fan = c < 470.0 ? smoothstep(420.0, 470.0, c) : exp(-(c - 470.0) / 120.0);
        vec2 ex = (size - vec2(cut * 0.5)) - px;
        float uu = (atan(ex.y, ex.x) - PI / 4.0) / 0.62;
        float blades = 0.55 + 0.45 * pow(cos(uu * 9.0), 2.0);
        float body = exp(-pow(uu * 1.25, 4.0)) * exp(-length(ex) / (0.42 * WH)) * blades;
        add += body * specAt(uu * 0.5 + 0.5) * fan * 0.55;
    }
    fragColor = vec4(clamp(col + add, 0.0, 1.0), 1.0);
}
)GLSL";
        return s;
    }

    constexpr float CRUISE_END = 960.F;  // formation-clock ms (prism_timeline.cpp)

    struct Wipe {
        PHLWINDOWREF to;
        double       startMs = 0;  // CLOCK_REALTIME
        float        stretch = 1.25F, k = 3.5F;
        float        fadeMs  = 0;  // formation-clock ms over which the leaving picture dissolves (0 = it stays)
        float        spec[24]  = {0.22F, 0.85F, 0.87F, 0.71F, 0.41F, 1.F};
        int          specN     = 2;
        bool         armed     = false;
    };

    class Mixer;
    class CMixPassElement : public IPassElement {
      public:
        CMixPassElement(Mixer* m, SP<Render::ITexture> a, SP<Render::ITexture> b, float c, const Wipe& w, const CBox& logical) :
            m_mixer(m), m_a(std::move(a)), m_b(std::move(b)), m_c(c), m_wipe(w), m_logical(logical) {}
        virtual std::vector<UP<IPassElement>> draw(Render::CRenderContext& ctx) override;
        virtual bool                needsLiveBlur(Render::CRenderContext&) override { return false; }
        virtual bool                needsPrecomputeBlur(Render::CRenderContext&) override { return false; }
        virtual std::optional<CBox> boundingBox(Render::CRenderContext&) override { return m_logical; }
        virtual CRegion             opaqueRegion(Render::CRenderContext&) override { return CRegion{m_logical}; }
        virtual bool                requiresFullDamage(Render::CRenderContext&) override { return true; }
        virtual const char*         passName() override { return "CShowOffMixPassElement"; }
        virtual ePassElementType    type() override { return EK_CUSTOM; }

      private:
        Mixer*               m_mixer;
        SP<Render::ITexture> m_a, m_b;
        float                m_c;
        Wipe                 m_wipe;
        CBox                 m_logical;
    };

    class Mixer {
      public:
        bool start() {
            m_stage = Event::bus()->m_events.render.stage.listen([this](const Event::SRenderStageEvent& e) {
                if (m_dead || !e.monitor)
                    return;
                try {
                    if (e.stage == RENDER_PRE) {
                        note('f');  // a frame begins (any stage this is loaded into: the frame log doubles as a probe)
                        pre(e.monitor);
                    } else if (e.stage == RENDER_POST)
                        note('e');  // its drawing calls are issued
                    else if (e.stage == RENDER_LAST_MOMENT && e.context)
                        draw(e.monitor, e.context->get());
                } catch (...) { m_dead = true; }  // stop mixing; the stage shows its windows as they are
            });
            return true;
        }

        ~Mixer() {
            m_stage.reset();
            m_watched.clear();
            m_presented.reset();
            // GL objects are left to the context: it may be gone or not current at unload.
        }

        std::string command(const std::string& args) {
            std::istringstream in(args);
            std::string        verb;
            in >> verb;
            if (verb == "frame") {
                std::string addr;
                in >> addr;
                const auto w = find(addr);
                const auto tex = texture(w);
                if (!tex || !tex->m_texID)
                    return "waiting\n";
                watch(w);
                for (const auto& entry : m_watched)
                    if (entry.window.lock() == w)
                        return std::to_string(entry.serial) + " " + std::to_string((int)tex->m_size.x) + " " +
                            std::to_string((int)tex->m_size.y) + "\n";
                return "waiting\n";
            }
            if (verb == "layer") {
                std::string prefix;
                in >> prefix;
                for (const auto& mon : State::monitorState()->monitors())
                    for (const auto& level : mon->m_layerSurfaceLayers)
                        for (const auto& ref : level) {
                            const auto layer = ref.lock();
                            if (!layer || !layer->mapped() || !layer->m_namespace.starts_with(prefix))
                                continue;
                            const auto res = layer->resource();
                            if (res && res->m_current.texture && res->m_current.texture->m_texID)
                                return "painted\n";
                        }
                return "waiting\n";
            }
            if (verb == "backup") {
                std::string addr;
                in >> addr;
                m_backup = find(addr);
                return "ok\n";
            }
            if (verb == "zoom") {
                double z = 1;
                in >> z;
                m_zoom = std::clamp(z, 1., 2.5);
                redraw();
                return "ok\n";
            }
            if (verb == "show") {
                std::string addr;
                in >> addr;
                const auto w = find(addr);
                if (!w)
                    return "no such window\n";
                m_cur        = w;
                m_wipe.armed = false;
                watch(w);
                redraw();
                return "ok\n";
            }
            if (verb == "wipe") {
                std::string addr;
                Wipe        w;
                in >> addr >> w.startMs;
                const auto to = find(addr);
                if (!to || w.startMs <= 0)
                    return "usage: showoffmix wipe 0xADDR START_MS [STRETCH K [fade=MS] RRGGBB...]\n";
                float stretch = 0, k = 0;
                if (in >> stretch >> k) {
                    w.stretch = std::clamp(stretch, 0.25F, 8.F);
                    w.k       = std::clamp(k, 0.5F, 16.F);
                    std::string hex;
                    int         n = 0;
                    while (n < 8 && in >> hex) {
                        if (hex.starts_with("fade=")) {
                            w.fadeMs = std::clamp((float)std::atof(hex.c_str() + 5), 0.F, 4000.F);
                            continue;
                        }
                        if (hex.size() == 7 && hex[0] == '#')
                            hex.erase(0, 1);
                        if (hex.size() != 6)
                            break;
                        const unsigned long v = std::strtoul(hex.c_str(), nullptr, 16);
                        w.spec[3 * n]         = ((v >> 16) & 255) / 255.F;
                        w.spec[3 * n + 1]     = ((v >> 8) & 255) / 255.F;
                        w.spec[3 * n + 2]     = (v & 255) / 255.F;
                        n++;
                    }
                    if (n >= 2)
                        w.specN = n;
                }
                w.to    = to;
                w.armed = true;
                m_wipe  = w;
                watch(to);
                redraw();
                return "ok\n";
            }
            if (verb == "dump") {
                std::string path;
                in >> path;
                FILE* f = path.empty() ? nullptr : fopen(path.c_str(), "w");
                if (!f)
                    return "cannot write\n";
                for (const auto& r : m_log)
                    fprintf(f, "%c %.3f %.1f\n", r.kind, r.ms, r.extra);
                fclose(f);
                const size_t n = m_log.size();
                m_log.clear();
                return std::to_string(n) + " events\n";
            }
            if (verb == "off") {
                m_cur.reset();
                m_wipe.armed = false;
                redraw();
                return "ok\n";
            }
            if (verb == "status" || verb.empty()) {
                char buf[256];
                snprintf(buf, sizeof buf, "showing %s, wipe %s, %zu events logged%s\n", m_cur.lock() ? "a window" : "nothing", m_wipe.armed ? "armed" : "none", m_log.size(),
                         m_dead ? ", stopped after an error" : m_broken ? ", shader failed" : "");
                return buf;
            }
            return "showoffmix show|wipe|frame|layer|backup|zoom|dump|status|off\n";
        }

        // called from the pass element with Hyprland's GL context current
        void render(Render::CRenderContext& ctx, const SP<Render::ITexture>& a, const SP<Render::ITexture>& b, float c, const Wipe& wipe) {
            if (m_broken || !a || !b || !a->m_texID || !b->m_texID)
                return;
            const auto mon = ctx.m_data.pMonitor.lock();
            if (!mon)
                return;
            const bool extA = a->m_type == Render::TEXTURE_EXTERNAL, extB = b->m_type == Render::TEXTURE_EXTERNAL;
            GLuint&    prog = m_prog[(extA ? 1 : 0) + (extB ? 2 : 0)];
            if (!prog && !(prog = build(extA, extB))) {
                m_broken = true;
                return;
            }
            GLint vp[4], program, vao, arrayBuf, activeTex, tex0, tex1, ext0 = 0, ext1 = 0;
            glGetIntegerv(GL_VIEWPORT, vp);
            if (vp[2] < 2 || vp[3] < 2)
                return;
            glGetIntegerv(GL_CURRENT_PROGRAM, &program);
            glGetIntegerv(GL_VERTEX_ARRAY_BINDING, &vao);
            glGetIntegerv(GL_ARRAY_BUFFER_BINDING, &arrayBuf);
            glGetIntegerv(GL_ACTIVE_TEXTURE, &activeTex);
            // A freshly imported stage buffer has no mip levels. Before
            // Hyprland first draws it, the default minifier may still
            // require them. Use our own complete, non-mipmapped sampler.
            if (!m_sampler) {
                glGenSamplers(1, &m_sampler);
                glSamplerParameteri(m_sampler, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
                glSamplerParameteri(m_sampler, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
                glSamplerParameteri(m_sampler, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
                glSamplerParameteri(m_sampler, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
            }
            GLint sampler0, sampler1;
            glActiveTexture(GL_TEXTURE0);
            glGetIntegerv(GL_SAMPLER_BINDING, &sampler0);
            glGetIntegerv(GL_TEXTURE_BINDING_2D, &tex0);
            if (extA)
                glGetIntegerv(GL_TEXTURE_BINDING_EXTERNAL_OES, &ext0);
            glActiveTexture(GL_TEXTURE1);
            glGetIntegerv(GL_SAMPLER_BINDING, &sampler1);
            glBindSampler(0, m_sampler);
            glBindSampler(1, m_sampler);
            glGetIntegerv(GL_TEXTURE_BINDING_2D, &tex1);
            if (extB)
                glGetIntegerv(GL_TEXTURE_BINDING_EXTERNAL_OES, &ext1);
            const GLboolean blend = glIsEnabled(GL_BLEND), scissor = glIsEnabled(GL_SCISSOR_TEST);

            // framebuffer px (top-left origin) -> clip, exactly as Hyprland projects its own boxes onto this target
            const auto  M  = g_pHyprRenderer->projectBoxToTarget(ctx, CBox{0, 0, 1, 1}).getMatrix();
            const float mw = mon->m_transformedSize.x, mh = mon->m_transformedSize.y;
            const float px[4][2] = {{0, 0}, {mw, 0}, {0, mh}, {mw, mh}};
            float       verts[16];
            for (int i = 0; i < 4; i++) {
                verts[4 * i]     = M[0] * px[i][0] + M[1] * px[i][1] + M[2];
                verts[4 * i + 1] = M[3] * px[i][0] + M[4] * px[i][1] + M[5];
                verts[4 * i + 2] = px[i][0] / mw;
                verts[4 * i + 3] = px[i][1] / mh;
            }
            if (!m_vao) {
                glGenVertexArrays(1, &m_vao);
                glGenBuffers(1, &m_vbo);
            }
            glDisable(GL_BLEND);
            glDisable(GL_SCISSOR_TEST);
            glUseProgram(prog);
            glActiveTexture(GL_TEXTURE0);
            glBindTexture(extA ? GL_TEXTURE_EXTERNAL_OES : GL_TEXTURE_2D, a->m_texID);
            glActiveTexture(GL_TEXTURE1);
            glBindTexture(extB ? GL_TEXTURE_EXTERNAL_OES : GL_TEXTURE_2D, b->m_texID);
            glUniform1i(glGetUniformLocation(prog, "a"), 0);
            glUniform1i(glGetUniformLocation(prog, "b"), 1);
            glUniform1f(glGetUniformLocation(prog, "c"), c);
            glUniform1f(glGetUniformLocation(prog, "k"), wipe.k);
            glUniform1f(glGetUniformLocation(prog, "specN"), wipe.specN);
            const float f = wipe.fadeMs > 0 ? std::clamp(c / wipe.fadeMs, 0.F, 1.F) : 0.F;
            glUniform1f(glGetUniformLocation(prog, "fade"), f * f * (3.F - 2.F * f));
            glUniform2f(glGetUniformLocation(prog, "size"), mw, mh);
            glUniform3fv(glGetUniformLocation(prog, "spec"), 8, wipe.spec);
            glBindVertexArray(m_vao);
            glBindBuffer(GL_ARRAY_BUFFER, m_vbo);
            glBufferData(GL_ARRAY_BUFFER, sizeof verts, verts, GL_STREAM_DRAW);
            glEnableVertexAttribArray(0);
            glVertexAttribPointer(0, 4, GL_FLOAT, GL_FALSE, 0, nullptr);
            glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
#ifdef SHOWOFF_PIXEL_PROBE
            // Diagnostic builds only. Sample the rendered target before
            // handing it to the compositor, independent of screencopy.
            if (c >= 690 && c < 940) {
                unsigned char pixels[4 * 16];
                glReadPixels(vp[0] + vp[2]/2, vp[1] + vp[3]/2, 16, 1, GL_RGBA, GL_UNSIGNED_BYTE, pixels);
                int rgb = 0;
                for (int i = 0; i < 16; ++i)
                    rgb += pixels[4*i] + pixels[4*i+1] + pixels[4*i+2];
                note('r', rgb);
            }
#endif

            glBindSampler(0, sampler0);
            glBindSampler(1, sampler1);
            glBindVertexArray(vao);
            glBindBuffer(GL_ARRAY_BUFFER, arrayBuf);
            glActiveTexture(GL_TEXTURE1);
            if (extB)
                glBindTexture(GL_TEXTURE_EXTERNAL_OES, ext1);
            glBindTexture(GL_TEXTURE_2D, tex1);
            glActiveTexture(GL_TEXTURE0);
            if (extA)
                glBindTexture(GL_TEXTURE_EXTERNAL_OES, ext0);
            glBindTexture(GL_TEXTURE_2D, tex0);
            glActiveTexture(activeTex);
            glUseProgram(program);
            if (blend)
                glEnable(GL_BLEND);
            if (scissor)
                glEnable(GL_SCISSOR_TEST);
        }

      private:
        struct Rec {
            char   kind;  // f/e = a frame begins/its draw calls end, s = a steady frame drawn, w = a wipe frame drawn,
                          // c = a deck stage's window committed (extra: which), p = presented
            double ms;    // CLOCK_MONOTONIC
            float  extra; // w: the formation clock
        };

        void note(char kind, float extra = 0) {
            if (m_log.size() < 400000)
                m_log.push_back({kind, monoMs(), extra});
        }

        static PHLWINDOW find(const std::string& addr) {
            const uintptr_t want = std::strtoull(addr.c_str(), nullptr, 16);
            if (!want)
                return nullptr;
            for (const auto& w : Desktop::windowState()->windows())
                if (w && (uintptr_t)w.get() == want)
                    return w;
            return nullptr;
        }

        // Log every commit of a deck stage's window as "c <ms> <n>", n = the order the mixer first met that window.
        void watch(const PHLWINDOW& w) {
            if (!w || std::ranges::any_of(m_watched, [&](const auto& x) { return x.window.lock() == w; }))
                return;
            const auto res = w->resource();
            if (!res)
                return;
            auto& x  = m_watched.emplace_back();
            x.window = w;
            x.commit = res->m_events.commit.listen([this, n = m_watched.size() - 1] {
                ++m_watched[n].serial;
                note('c', n);
            });
        }

        static SP<Render::ITexture> texture(const PHLWINDOW& w) {
            if (!w || !w->mapped())
                return nullptr;
            const auto res = w->resource();
            return res ? res->m_current.texture : nullptr;
        }

        void redraw() {
            for (const auto& mon : State::monitorState()->monitors())
                if (mon)
                    g_pHyprRenderer->damageMonitor(mon);
        }

        // formation-clock ms of the armed wipe now; < 0 before it starts
        float clock() const { return m_wipe.armed ? (float)((realMs() - m_wipe.startMs) / m_wipe.stretch) : -1.F; }

        // A frame is about to be drawn. While a wipe is on screen every frame is a whole frame.
        void pre(const PHLMONITOR& mon) {
            if (!m_presented) {
                m_presented = mon->m_events.presented.listen([this](const Time::steady_tp&) { note('p'); });
            }
            const float c = clock();
            if (c >= 0 && c < CRUISE_END)
                mon->addDamage(CBox{0, 0, mon->m_transformedSize.x, mon->m_transformedSize.y});
        }

        void draw(const PHLMONITOR& mon, Render::CRenderContext& ctx) {
            if (g_pSessionLockManager && g_pSessionLockManager->isSessionLocked())
                return; // the lock screen is what is on show
            float c = clock();
            if (m_wipe.armed && c >= CRUISE_END) {  // the wipe is over: the arriving deck is the one on show
                m_cur        = m_wipe.to;
                m_wipe.armed = false;
                c = -1;
            }
            const auto cur  = m_cur.lock();
            auto texA = texture(cur);
            if (!texA) {
                texA = texture(m_backup.lock());
                if (!texA) {
                    if (cur)
                        note('x');
                    return;
                }
                note('b');
            }
            const auto size = mon->m_transformedSize;
            const auto texB = c >= 0 ? texture(m_wipe.to.lock()) : nullptr;
            if (texB) {
                note('w', c);
                const CBox logical{0, 0, mon->m_size.x, mon->m_size.y};
                g_pHyprRenderer->addPassElement(ctx, makeUnique<CMixPassElement>(this, texA, texB, c, m_wipe, logical));
                g_pHyprRenderer->damageMonitor(mon);  // and the next frame, whatever the stages do
                return;
            }
            for (const auto& entry : m_watched)
                if (entry.window.lock() == cur) {
                    note('s', entry.serial);
                    break;
                }
            CTexPassElement::SRenderData data;
            data.tex = texA;
            // Zoom from the top right. Never magnify a source texel beyond a panel pixel.
            const double z = std::clamp(std::min({m_zoom, texA->m_size.x / size.x, texA->m_size.y / size.y}), 1., 2.5);
            data.box = CBox{size.x * (1. - z), 0.0, size.x * z, size.y * z};
            if (z > 1.)
                note('z', z);
            g_pHyprRenderer->addPassElement(ctx, makeUnique<CTexPassElement>(std::move(data)));
        }

        static GLuint compile(GLenum type, const std::string& src) {
            const GLuint sh = glCreateShader(type);
            const char*  p  = src.c_str();
            glShaderSource(sh, 1, &p, nullptr);
            glCompileShader(sh);
            GLint ok = 0;
            glGetShaderiv(sh, GL_COMPILE_STATUS, &ok);
            if (!ok) {
                char log[1024] = "";
                glGetShaderInfoLog(sh, sizeof log, nullptr, log);
                if (const char* p = getenv("SHOWOFF_MIX_DEBUG"))
                    if (FILE* f = fopen(p, "a")) {
                        fprintf(f, "shader: %s\n", log);
                        fclose(f);
                    }
                glDeleteShader(sh);
                return 0;
            }
            return sh;
        }

        static GLuint build(bool extA, bool extB) {
            const std::string vs = "#version 300 es\nlayout(location=0) in vec4 v;\nout vec2 uv;\n"
                                   "void main(){ gl_Position = vec4(v.xy, 0.0, 1.0); uv = v.zw; }\n";
            const GLuint v = compile(GL_VERTEX_SHADER, vs), f = compile(GL_FRAGMENT_SHADER, fragment(extA, extB));
            if (!v || !f)
                return 0;
            const GLuint prog = glCreateProgram();
            glAttachShader(prog, v);
            glAttachShader(prog, f);
            glLinkProgram(prog);
            glDeleteShader(v);
            glDeleteShader(f);
            GLint ok = 0;
            glGetProgramiv(prog, GL_LINK_STATUS, &ok);
            if (!ok) {
                glDeleteProgram(prog);
                return 0;
            }
            return prog;
        }

        PHLWINDOWREF        m_cur, m_backup;
        double              m_zoom = 1.;
        Wipe                m_wipe;
        std::vector<Rec>    m_log;
        struct Watched {
            PHLWINDOWREF        window;
            uint64_t            serial = 0;
            CHyprSignalListener commit;
        };
        std::vector<Watched> m_watched;
        CHyprSignalListener  m_stage, m_presented;
        GLuint              m_prog[4] = {}, m_vao = 0, m_vbo = 0, m_sampler = 0;
        bool                m_dead = false, m_broken = false;
    };

    std::vector<UP<IPassElement>> CMixPassElement::draw(Render::CRenderContext& ctx) {
        try {
            m_mixer->render(ctx, m_a, m_b, m_c, m_wipe);
        } catch (...) {}
        return {};
    }

    std::unique_ptr<Mixer>     mixer;
    SP<IPC::Socket1::SCommand> ctlCommand;

    IPC::Socket1::SResponse hyprctl(const IPC::Socket1::SRequest& req) {
        try {
            std::string args = req.command;
            if (const auto sp = args.find(' '); sp != std::string::npos)
                args = args.substr(sp + 1);
            else
                args.clear();
            return IPC::Socket1::SResponse{mixer ? mixer->command(args) : "the mixer is off\n"};
        } catch (...) { return IPC::Socket1::SResponse{"error\n"}; }
    }
}

#pragma GCC visibility pop

APICALL EXPORT std::string PLUGIN_API_VERSION() {
    return HYPRLAND_API_VERSION;
}

APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE handle) {
    const PLUGIN_DESCRIPTION_INFO info{"hypr-showoff-mixer", "BrOS Show Off: mixes the show's deck stages with the Prism wipe (stage only)", "HyprBro", "0.1.0"};
    PHANDLE = handle;
    if (std::string_view(__hyprland_api_get_hash()) != __hyprland_api_get_client_hash())
        return info;
    try {
        std::string why;
        // The show's stage sets this; a session never does, so the mixer stays inert anywhere else.
        const char* stage = getenv("HYPRBRO_SHOWOFF_STAGE");
        if (stage && std::string_view(stage) == "1" && hbsafety::versionAllowed(HyprlandAPI::getHyprlandVersion(handle).tag, why)) {
            auto candidate = std::make_unique<Mixer>();
            if (candidate->start()) {
                mixer      = std::move(candidate);
                ctlCommand = HyprlandAPI::registerHyprCtlCommand(handle, IPC::Socket1::SCommand{.name = "showoffmix", .match = IPC::Socket1::COMMAND_MATCH_PREFIX, .handler = hyprctl});
            }
        }
    } catch (...) {
        // Stay inert: the show falls back to its other transitions.
    }
    return info;
}

APICALL EXPORT void PLUGIN_EXIT() {
    if (ctlCommand)
        HyprlandAPI::unregisterHyprCtlCommand(PHANDLE, ctlCommand);
    ctlCommand.reset();
    mixer.reset();
}
