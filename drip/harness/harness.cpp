// Offscreen test harness: renders any drip effect over a background into raw RGBA frames, without Wayland or
// Hyprland. Use harness/render.sh rather than calling this directly.
//
//   harness --window w.rgba --wsize 1100x660 --bg bg.rgba --fb 1920x1080 --box 400,260,1100,660
//           --frames 12 --out DIR [--effect burn|scatter|glitch-out|stardust|liquid|portal|glitch|spiral|smoke|slime|shatter|unravel|eclipse|daybreak|silk|sleeve|pour|nightcap|weave]
//           [--fire inferno|spirit|hellfire|palette|rainbow] [--seed 0.37] [--duration 1.8] [--scale 1.5]
//           [--only surface|flames|particles] [--progress 0.4 | --at 0.1,0.4,0.7] [--bench] [--quality 1]
//           [--plain] [--pull]   Unravel: the plain knit; the pointer was moving along --slash-angle
//           [--quiet] [--point X,Y]   Silk, Sleeve: the calm one; where it comes from and goes to, in fb px
//           [--smoke-theme "#muted #surface #accent"]
//           [--combo 1|2|3] [--slash-angle RADIANS] [--plain] [--pull] [--at P1,P2,...] [--bounds]
//           [--force 0..1] [--impact X,Y] [--camera-angle DEGREES] [--less-motion]
//           [--opacity 0.85] [--radius 28] [--power 4] [--noglass] [--scanlines 1|0]
//
// Close effects (burn, scatter, glitch-out) draw straight over the background, exactly like the plugin draws
// a closing window's snapshot. Open effects (drop-ins) emulate Hyprland 0.57's window-transformer pipeline:
//   1. the "canvas": the window with rounded corners, opacity, a rainbow border and a soft shadow
//      (what Hyprland renders into the transformer input),
//   2. the effect transforms the canvas (content) and the blur alpha matte (white rounded rect) separately,
//   3. composite: content + blurred background * (1 - content alpha) * matte.r, over the background
//      (Hyprland's surface shader with a blur alpha matte). --noglass skips the blur.
#include "../plugin/rules.hpp"
#include "../effect/Effects.hpp"
#include "../../core/lib/gl_program.h"
#include "../../core/lib/offscreen_egl.h"
#include "../../kickflip/plugin/shaders.hpp"

#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES2/gl2ext.h>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

static std::vector<unsigned char> readFile(const std::string& path) {
    std::vector<unsigned char> d;
    FILE*                      f = fopen(path.c_str(), "rb");
    if (!f) {
        fprintf(stderr, "cannot open %s\n", path.c_str());
        exit(1);
    }
    fseek(f, 0, SEEK_END);
    d.resize(ftell(f));
    fseek(f, 0, SEEK_SET);
    if (fread(d.data(), 1, d.size(), f) != d.size()) {
        fprintf(stderr, "short read %s\n", path.c_str());
        exit(1);
    }
    fclose(f);
    return d;
}

static GLuint uploadRGBA(const unsigned char* px, int w, int h, bool premultiply) {
    std::vector<unsigned char> d(px, px + (size_t)w * h * 4);
    if (premultiply)
        for (size_t i = 0; i < d.size(); i += 4) {
            unsigned a = d[i + 3];
            for (int c = 0; c < 3; c++) d[i + c] = (unsigned char)((d[i + c] * a + 127) / 255);
        }
    GLuint t;
    glGenTextures(1, &t);
    glBindTexture(GL_TEXTURE_2D, t);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, d.data());
    return t;
}

static GLuint program(const char* vs, const char* fs, const char* attribute = "c") {
    char log[2048] = {};
    GLuint p = bros_link_program(vs, fs, attribute, log, sizeof log);
    if (!p) {
        fprintf(stderr, "preview shader: %s\n", log);
        exit(1);
    }
    return p;
}

struct SFB {
    GLuint tex = 0, fbo = 0;
    int    w = 0, h = 0;
};
static SFB makeFB(int w, int h) {
    SFB f;
    f.w = w;
    f.h = h;
    glGenTextures(1, &f.tex);
    glBindTexture(GL_TEXTURE_2D, f.tex);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, w, h, 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
    glGenFramebuffers(1, &f.fbo);
    glBindFramebuffer(GL_FRAMEBUFFER, f.fbo);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, f.tex, 0);
    return f;
}

// The installed preview worker already has the real window renderers.
// Submit tiny draws too: drivers can defer native code until the first draw.
static int warmShaders() {
    using namespace kickflip::shaders;
    const auto target = makeFB(64, 64);
    if (glCheckFramebufferStatus(GL_FRAMEBUFFER) != GL_FRAMEBUFFER_COMPLETE) return 1;
    glViewport(0, 0, target.w, target.h);
    // A one-pixel sampler can take a different driver path from window snapshots.
    const std::vector<unsigned char> white(128 * 96 * 4, 255);
    const GLuint tex = uploadRGBA(white.data(), 128, 96, false);
    const std::string face = std::string{FACE_FS_HEAD} + SCANLINES_GLSL + FACE_FS_BODY;
    const std::string rays = std::string{FACE_FS_HEAD} + SCANLINES_GLSL + RAYS_FS_BODY;
    const float quad[] = {-1,-1,0,1, 0,0, 0,0,-1,  1,-1,0,1, 1,0, 0,0,-1,
                          -1, 1,0,1, 0,1, 0,0,-1,  1, 1,0,1, 1,1, 0,0,-1};
    GLuint vao, vbo;
    glGenVertexArrays(1, &vao);
    glBindVertexArray(vao);
    glGenBuffers(1, &vbo);
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    glBufferData(GL_ARRAY_BUFFER, sizeof quad, quad, GL_STATIC_DRAW);
    for (int i = 0; i < 3; ++i) glEnableVertexAttribArray(i);
    glVertexAttribPointer(0, 4, GL_FLOAT, GL_FALSE, 36, nullptr);
    glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, 36, (void*)16);
    glVertexAttribPointer(2, 3, GL_FLOAT, GL_FALSE, 36, (void*)24);
    for (GLuint id : {program(FACE_VS, face.c_str(), nullptr), program(BACKDROP_VS, BACKDROP_FS, nullptr),
                      program(BACKDROP_VS, BLIT_FS, nullptr), program(BACKDROP_VS, rays.c_str(), nullptr)}) {
        glUseProgram(id);
        glUniform2f(glGetUniformLocation(id, "uRes"), 64, 64);
        glUniform2f(glGetUniformLocation(id, "uFacePx"), 64, 64);
        glUniform1i(glGetUniformLocation(id, "uRainbowN"), 2);
        glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
        glDeleteProgram(id);
    }
    glBindVertexArray(0);
    glDeleteBuffers(1, &vbo);
    glDeleteVertexArrays(1, &vao);

    drip::EffectLibrary fx;
    std::string error, warnings;
    if (!fx.init(error, warnings)) return 1;
    drip::FrameInput in;
    in.windowTex = tex;
    in.projection[0] = 2.f / target.w;
    in.projection[4] = -2.f / target.h;
    in.projection[6] = -1.f;
    in.projection[7] = 1.f;
    in.fbSize[0] = target.w;
    in.fbSize[1] = target.h;
    in.box[0] = in.box[1] = 8;
    in.box[2] = in.box[3] = 48;
    in.progress = in.time = .4f;
    for (int i = 0; i < drip::kKinds; ++i) fx.draw(static_cast<drip::Kind>(i), in);
    for (in.fire = 1; in.fire < burn::kFireVariants; ++in.fire)
        if (fx.prepareFire(in.fire, error)) fx.draw(drip::Kind::BURN, in);
    glFinish();
    fx.destroy();
    return !error.empty() || !warnings.empty() || glGetError() != GL_NO_ERROR;
}

static void parse2(const char* s, int& a, int& b) {
    if (sscanf(s, "%dx%d", &a, &b) != 2) {
        fprintf(stderr, "bad WxH: %s\n", s);
        exit(1);
    }
}

// Superellipse-cornered rounded rect SDF (same formula as fx_common.glsl).
static float rrSDF(float px, float py, float hw, float hh, float r, float pw) {
    r        = std::min(r, std::min(hw, hh));
    float qx = std::fabs(px) - hw + r, qy = std::fabs(py) - hh + r;
    float mx = std::max(qx, 0.f), my = std::max(qy, 0.f);
    float corner = std::pow(std::pow(mx, pw) + std::pow(my, pw), 1.f / pw);
    return corner + std::min(std::max(qx, qy), 0.f) - r;
}

int main(int argc, char** argv) {
    std::string winPath, bgPath, outDir = ".", only = "all", effect = "burn", fire = "inferno", palette;
    int         ww = 0, wh = 0, fbw = 1920, fbh = 1080, frames = 12;
    float       box[4] = {400, 260, 1100, 660}, seed = 0.37f, duration = -1.f, scale = 1.5f, single = -1.f;
    float       opacity = 0.85f, radiusL = 28.f, power = 4.f, quality = 1.f;
    std::vector<float> moments;
    bool        bench = false, glass = true, noBack = false;
    float       scanlinesOn = 1.f;
    float       slashAngle = .4f;
    int         combo = 1;
    bool        quietSilk = false, pointed = false;
    float       point[2] = {};
    bool        plainKnit = false, caught = false, pulled = false, showBounds = false;
    float       force = .5f, impact[2] = {.5f,.5f}, cameraAngle = 0.f;
    bool        lessMotion = false;
    drip::SmokeTheme smokeTheme;
    const bool warm = argc == 2 && !strcmp(argv[1], "--warm-shaders");
    for (int i = 1; !warm && i < argc; i++) {
        std::string a    = argv[i];
        auto        next = [&]() -> const char* {
            if (i + 1 >= argc) {
                fprintf(stderr, "missing value for %s\n", a.c_str());
                exit(1);
            }
            return argv[++i];
        };
        if (a == "--window") winPath = next();
        else if (a == "--wsize") parse2(next(), ww, wh);
        else if (a == "--bg") bgPath = next();
        else if (a == "--fb") parse2(next(), fbw, fbh);
        else if (a == "--box") {
            if (sscanf(next(), "%f,%f,%f,%f", &box[0], &box[1], &box[2], &box[3]) != 4) {
                fprintf(stderr, "bad --box\n");
                return 1;
            }
        } else if (a == "--frames") frames = atoi(next());
        else if (a == "--out") outDir = next();
        else if (a == "--force" || a == "--camera-angle") {
            const char* value = next();
            char* end = nullptr;
            const float parsed = std::strtof(value,&end);
            const bool isForce = a == "--force";
            if (end == value || *end || !std::isfinite(parsed) ||
                (isForce ? parsed < 0.f || parsed > 1.f : std::abs(parsed) > 75.f)) {
                fprintf(stderr,"%s expects %s\n",a.c_str(),isForce ? "0..1" : "-75..75 degrees");
                return 1;
            }
            (isForce ? force : cameraAngle) = parsed;
        } else if (a == "--impact") {
            caught = true;
            char trailing;
            if (sscanf(next(), "%f,%f%c", impact, impact+1,&trailing) != 2 ||
                !(impact[0] >= 0.f && impact[0] <= 1.f && impact[1] >= 0.f && impact[1] <= 1.f)) {
                fprintf(stderr,"--impact expects two UV coordinates from 0 to 1\n");
                return 1;
            }
        } else if (a == "--less-motion") lessMotion = true;
        else if (a == "--combo") {
            const std::string value(next());
            if (value != "1" && value != "2" && value != "3") {
                fprintf(stderr,"--combo takes 1, 2 or 3\n");
                return 1;
            }
            combo = value[0] - '0';
        } else if (a == "--slash-angle") {
            const char* value = next();
            char* end = nullptr;
            slashAngle = std::strtof(value, &end);
            if (end == value || *end || !std::isfinite(slashAngle)) {
                fprintf(stderr,"--slash-angle takes a finite heading in radians\n");
                return 1;
            }
        }
        else if (a == "--plain") plainKnit = true;
        else if (a == "--quiet") quietSilk = true;
        else if (a == "--point") {
            pointed = true;
            if (sscanf(next(), "%f,%f", point, point + 1) != 2) return fprintf(stderr, "--point expects X,Y in fb px\n"), 1;
        }
        else if (a == "--pull") pulled = true;
        else if (a == "--bounds") showBounds = true;
        else if (a == "--seed") seed = atof(next());
        else if (a == "--duration") duration = atof(next());
        else if (a == "--scale") scale = atof(next());
        else if (a == "--only") only = next();
        else if (a == "--progress") single = atof(next());
        else if (a == "--at") {
            for (const char* c = next(); *c;) {
                char* end = nullptr;
                moments.push_back(std::strtof(c, &end));
                if (end == c) return fprintf(stderr, "--at expects comma-separated progress values\n"), 1;
                c = *end == ',' ? end + 1 : end;
            }
        }
        else if (a == "--bench") bench = true;
        else if (a == "--effect") effect = next();
        else if (a == "--fire") fire = next();
        else if (a == "--palette") palette = next();
        else if (a == "--smoke-theme") {
            if (!drip::SmokeTheme::parse(next(), smokeTheme)) {
                fprintf(stderr, "--smoke-theme expects three #rrggbb colors: muted, surface, accent\n");
                return 1;
            }
        }
        else if (a == "--quality") quality = atof(next());
        else if (a == "--opacity") opacity = atof(next());
        else if (a == "--radius") radiusL = atof(next());
        else if (a == "--power") power = atof(next());
        else if (a == "--noglass") glass = false;
        else if (a == "--noback") noBack = true;
        else if (a == "--scanlines") scanlinesOn = atof(next());
        else {
            fprintf(stderr, "unknown arg %s\n", a.c_str());
            return 1;
        }
    }
    if (!warm && (winPath.empty() || !ww)) {
        fprintf(stderr, "need --window and --wsize\n");
        return 1;
    }
    const drip::Kind kind = drip::kindFromName(effect);
    if (kind == drip::Kind::NONE) {
        fprintf(stderr, "unknown effect %s\n", effect.c_str());
        return 1;
    }
    const auto fireSpec = hyprdrip::config::parseFire(fire);
    if (!fireSpec) {
        fprintf(stderr, "--fire expects inferno, spirit, hellfire, palette, rainbow, custom or 2–4 #RRGGBB stops\n");
        return 1;
    }
    hyprdrip::config::SPalette deckPalette;
    if (!palette.empty() && !hyprdrip::config::parsePalette(palette, deckPalette)) {
        fprintf(stderr, "--palette expects 2–8 hex stops\n");
        return 1;
    }
    const int fireId = fireSpec->variant;
    if (lessMotion && kind == drip::Kind::SHATTER) duration = drip::shatterReducedDuration;
    else if (duration <= 0) duration = drip::defaultDuration(kind, plainKnit);
    const bool openFx = drip::isOpenKind(kind);

    // Surfaceless EGL + GLES 3.x
    EGLDisplay dpy = bros_offscreen_display();
    if (!dpy) {
        fprintf(stderr, "eglInitialize failed\n");
        return 1;
    }
    eglBindAPI(EGL_OPENGL_ES_API);
    EGLConfig cfg = bros_offscreen_config(dpy, EGL_OPENGL_ES3_BIT);
    const EGLint ctxAttr[] = {EGL_CONTEXT_MAJOR_VERSION, 3, EGL_CONTEXT_MINOR_VERSION, 2, EGL_NONE};
    EGLContext   ctx       = eglCreateContext(dpy, cfg, EGL_NO_CONTEXT, ctxAttr);
    if (ctx == EGL_NO_CONTEXT || !eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, ctx)) {
        fprintf(stderr, "no GLES 3.2 surfaceless context\n");
        return 1;
    }

    if (warm) {
        const int result = warmShaders();
        eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, EGL_NO_CONTEXT);
        eglDestroyContext(dpy, ctx);
        eglTerminate(dpy);
        return result;
    }
    const auto winPx = readFile(winPath);
    GLuint     bgTex = 0;
    if (!bgPath.empty()) bgTex = uploadRGBA(readFile(bgPath).data(), fbw, fbh, true);

    // ---- window texture: the plain snapshot (close effects) or the transformer canvas (open effects)
    GLuint winTex = 0, matteTex = 0;
    float  texUV[9];
    const float radiusPx = radiusL * scale;
    if (!openFx) {
        winTex = uploadRGBA(winPx.data(), ww, wh, true);
        const float m[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1};
        memcpy(texUV, m, sizeof m);
    } else {
        // canvas in window-texture pixels: window + 2 px*scale rainbow border + soft shadow
        const int   pad = (int)std::ceil(14.f * scale);
        const int   cw = ww + 2 * pad, chh = wh + 2 * pad;
        const float bw = 2.f * scale;
        const float rainbow[5][3] = {{1, .27f, .27f}, {1, .87f, .27f}, {.27f, .85f, .45f}, {.32f, .52f, 1}, {.71f, .41f, 1}};
        std::vector<unsigned char> canvas((size_t)cw * chh * 4), matte((size_t)cw * chh * 4);
        for (int y = 0; y < chh; y++)
            for (int x = 0; x < cw; x++) {
                const float wx = x + 0.5f - pad, wy = y + 0.5f - pad;
                const float sd = rrSDF(wx - ww * 0.5f, wy - wh * 0.5f, ww * 0.5f, wh * 0.5f, radiusPx, power);
                float r = 0, g = 0, b = 0, a = 0;  // premultiplied
                const float in = std::clamp(0.5f - sd, 0.f, 1.f);
                if (in > 0.f) {
                    const int    sx = std::clamp((int)wx, 0, ww - 1), sy = std::clamp((int)wy, 0, wh - 1);
                    const auto*  p  = &winPx[((size_t)sy * ww + sx) * 4];
                    const float  wa = p[3] / 255.f * opacity * in;
                    r = p[0] / 255.f * wa;
                    g = p[1] / 255.f * wa;
                    b = p[2] / 255.f * wa;
                    a = wa;
                }
                // border ring (outside the window box, like Hyprland's border decoration), angle gradient
                const float ring = std::clamp(0.5f + sd, 0.f, 1.f) * std::clamp(bw + 0.5f - sd, 0.f, 1.f);
                if (ring > 0.f) {
                    float ang = std::atan2(wy - wh * 0.5f, wx - ww * 0.5f) / 6.2831853f + 0.5f;
                    float f   = ang * 5.f;
                    int   i0  = (int)f % 5, i1 = (i0 + 1) % 5;
                    float u   = f - std::floor(f);
                    for (int c = 0; c < 3; c++) {
                        float v = rainbow[i0][c] * (1 - u) + rainbow[i1][c] * u;
                        (c == 0 ? r : c == 1 ? g : b) += v * ring * (1 - a);
                    }
                    a += ring * (1 - a);
                }
                if (sd > bw) {  // soft shadow
                    const float sa = 0.28f * std::exp(-(sd - bw) / (5.f * scale)) * (1 - a);
                    a += sa;
                }
                auto* o = &canvas[((size_t)y * cw + x) * 4];
                o[0] = (unsigned char)std::lround(std::clamp(r, 0.f, 1.f) * 255);
                o[1] = (unsigned char)std::lround(std::clamp(g, 0.f, 1.f) * 255);
                o[2] = (unsigned char)std::lround(std::clamp(b, 0.f, 1.f) * 255);
                o[3] = (unsigned char)std::lround(std::clamp(a, 0.f, 1.f) * 255);
                // Hyprland's blur alpha matte: cleared (0,0,0,1), white rounded rect at the window box
                const float m = std::clamp(0.5f - sd, 0.f, 1.f);
                auto*       q = &matte[((size_t)y * cw + x) * 4];
                q[0] = q[1] = q[2] = (unsigned char)std::lround(m * 255);
                q[3] = 255;
            }
        winTex   = uploadRGBA(canvas.data(), cw, chh, false);
        matteTex = uploadRGBA(matte.data(), cw, chh, false);
        // window uv -> canvas tex coords
        const float m[9] = {(float)ww / cw, 0, 0, 0, (float)wh / chh, 0, (float)pad / cw, (float)pad / chh, 1};
        memcpy(texUV, m, sizeof m);
    }

    SFB main = makeFB(fbw, fbh);
    SFB fxOut, matteOut, blurA, blurB;
    if (openFx) {
        fxOut    = makeFB(fbw, fbh);
        matteOut = makeFB(fbw, fbh);
        blurA    = makeFB(fbw / 4, fbh / 4);
        blurB    = makeFB(fbw / 4, fbh / 4);
    }

    // full-screen helpers
    const char* blitVs = "#version 300 es\nlayout(location=0) in vec2 c; out vec2 uv; void main(){ uv=vec2(c.x,c.y); gl_Position=vec4(c.x*2.0-1.0, 1.0-c.y*2.0, 0.0, 1.0);}";
    const char* blitFs = "#version 300 es\nprecision highp float; in vec2 uv; uniform sampler2D t; out vec4 o; void main(){ o=texture(t,uv);}";
    const char* fsVs   = "#version 300 es\nlayout(location=0) in vec2 c; void main(){ gl_Position=vec4(c*2.0-1.0, 0.0, 1.0);}";
    const char* blurFs = "#version 300 es\nprecision highp float; uniform sampler2D t; uniform vec2 dir; out vec4 o;\n"
                         "void main(){ vec2 sz=vec2(textureSize(t,0)); vec2 uv=gl_FragCoord.xy/sz; vec4 s=vec4(0.0); float W=0.0;\n"
                         " for(int i=-8;i<=8;i++){ float w=exp(-float(i*i)/24.0); s+=texture(t,uv+dir*float(i)/sz)*w; W+=w; } o=s/W; }";
    const char* compFs = "#version 300 es\nprecision highp float; uniform sampler2D fx, matte, blur; uniform vec2 size; uniform int glass; out vec4 o;\n"
                         "void main(){ vec2 uv=gl_FragCoord.xy/size; vec4 c=texture(fx,uv);\n"
                         " if(glass==1){ float m=clamp(texture(matte,uv).r,0.0,1.0); vec4 b=texture(blur,uv);\n"
                         "  b.rgb = mix(vec3(dot(b.rgb,vec3(0.3,0.59,0.11))), b.rgb, 1.15) * 0.92 + 0.02; c += vec4(b.rgb,1.0)*(1.0-c.a)*m; }\n"
                         " o=c; }";
    GLuint blitProg = program(blitVs, blitFs);
    GLuint blurProg = openFx ? program(fsVs, blurFs) : 0;
    GLuint compProg = openFx ? program(fsVs, compFs) : 0;

    GLuint quadVao;  // for the helpers (the effect's VAO is internal)
    {
        static const float corners[] = {0, 0, 1, 0, 0, 1, 1, 1};
        GLuint             vbo;
        glGenVertexArrays(1, &quadVao);
        glBindVertexArray(quadVao);
        glGenBuffers(1, &vbo);
        glBindBuffer(GL_ARRAY_BUFFER, vbo);
        glBufferData(GL_ARRAY_BUFFER, sizeof corners, corners, GL_STATIC_DRAW);
        glEnableVertexAttribArray(0);
        glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, nullptr);
    }
    auto fullscreen = [&](GLuint prog) {
        glUseProgram(prog);
        glBindVertexArray(quadVao);
        glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
    };

    // blurred background (quarter res, 2x separable gaussian), only for the glass emulation
    if (openFx && bgTex) {
        glDisable(GL_BLEND);
        glBindFramebuffer(GL_FRAMEBUFFER, blurA.fbo);
        glViewport(0, 0, blurA.w, blurA.h);
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, bgTex);
        glUseProgram(blitProg);
        glUniform1i(glGetUniformLocation(blitProg, "t"), 0);
        fullscreen(blitProg);
        for (int it = 0; it < 3; it++) {
            for (int axis = 0; axis < 2; axis++) {
                SFB& src = axis == 0 ? blurA : blurB;
                SFB& dst = axis == 0 ? blurB : blurA;
                glBindFramebuffer(GL_FRAMEBUFFER, dst.fbo);
                glUseProgram(blurProg);
                glBindTexture(GL_TEXTURE_2D, src.tex);
                glUniform1i(glGetUniformLocation(blurProg, "t"), 0);
                glUniform2f(glGetUniformLocation(blurProg, "dir"), axis == 0 ? 1.f : 0.f, axis == 0 ? 0.f : 1.f);
                fullscreen(blurProg);
            }
        }
    }

    drip::EffectLibrary fx;
    std::string         err, warn;
    if (!fx.init(err, warn, kind == drip::Kind::BURN)) {
        fprintf(stderr, "effect init failed: %s\n", err.c_str());
        return 1;
    }
    if (!warn.empty()) fprintf(stderr, "WARNING: %s", warn.c_str());
    if (!fx.ready(kind)) {
        fprintf(stderr, "effect %s is not available (see warnings)\n", effect.c_str());
        return 1;
    }
    if (kind == drip::Kind::BURN && fireId && !fx.prepareFire(fireId, err)) {
        fprintf(stderr, "fire shader init failed: %s\n", err.c_str());
        return 1;
    }
    auto&      burnFx = fx.burnEffect();
    const bool flamesOk = burnFx.enableFlames, particlesOk = burnFx.enableParticles;
    if (only != "all") {
        burnFx.enableSurface   = only == "surface";
        burnFx.enableFlames    = only == "flames" && flamesOk;
        burnFx.enableParticles = only == "particles" && particlesOk;
    }

    drip::FrameInput in;
    in.windowTex      = winTex;
    const float proj[9] = {2.f / fbw, 0, 0, 0, -2.f / fbh, 0, -1, 1, 1};  // px (y down) -> clip
    memcpy(in.projection, proj, sizeof proj);
    memcpy(in.texUV, texUV, sizeof texUV);
    in.fbSize[0] = fbw;
    in.fbSize[1] = fbh;
    memcpy(in.box, box, sizeof box);
    in.scale      = scale;
    in.seed       = seed;
    in.alpha      = 1.f;
    in.fire       = fireId;
    if (!palette.empty() && !fireSpec->rainbow) {
        in.paletteN = deckPalette.n;
        memcpy(in.palette, deckPalette.rgb, sizeof in.palette);
    }
    if (fireId == 4) {
        in.paletteN = fireSpec->stops.n;
        memcpy(in.palette, fireSpec->stops.rgb, sizeof in.palette);
    }
    in.smokeTheme = smokeTheme;
    in.slashAngle = slashAngle;
    in.combo = combo;
    in.plainKnit = plainKnit;
    in.quietSilk = quietSilk;
    in.pointed = pointed;
    for (int i = 0; i < 2; ++i) in.point[i] = (point[i] - box[i]) / scale;
    in.exact = true;
    in.caught = caught;
    in.pulled = pulled;
    in.force = force;
    std::copy(impact,impact+2,in.impact);
    in.cameraAngle = cameraAngle;
    in.shatterReducedMotion = lessMotion && kind == drip::Kind::SHATTER;
    in.captureSlimeBackdrop = kind == drip::Kind::SLIME && bgTex && !noBack;
    in.radius     = radiusPx;
    in.roundPower = power;
    in.quality    = quality;
    in.scanlines  = scanlinesOn;
    if (openFx && bgTex && !noBack) {  // what is behind the window (the plugin passes Hyprland's main FB)
        in.backTex         = bgTex;
        const float bu[9] = {1.f / fbw, 0, 0, 0, 1.f / fbh, 0, 0, 0, 1};
        memcpy(in.backUV, bu, sizeof bu);
    }

    if (showBounds) {
        float r[4];
        drip::effectBounds(kind, in, r);
        printf("bounds %.0f %.0f %.0f %.0f\n", r[0], r[1], r[2], r[3]);
    }

    auto drawBg = [&](GLuint fbo) {
        glBindFramebuffer(GL_FRAMEBUFFER, fbo);
        glViewport(0, 0, fbw, fbh);
        glDisable(GL_BLEND);
        glClearColor(0.08f, 0.08f, 0.1f, 1.f);
        glClear(GL_COLOR_BUFFER_BIT);
        if (bgTex) {
            glActiveTexture(GL_TEXTURE0);
            glBindTexture(GL_TEXTURE_2D, bgTex);
            glUseProgram(blitProg);
            glUniform1i(glGetUniformLocation(blitProg, "t"), 0);
            fullscreen(blitProg);
        }
    };

    // the effect's own work for one frame (what the plugin's transform()/pass element does)
    auto effectWork = [&](float progress) {
        in.progress = progress;
        in.time     = progress * duration;
        if (!openFx) {
            glBindFramebuffer(GL_FRAMEBUFFER, main.fbo);
            glViewport(0, 0, fbw, fbh);
            in.matte = 0;
            fx.draw(kind, in);
            return;
        }
        for (int pass = 0; pass < (glass ? 2 : 1); pass++) {
            SFB& o = pass == 0 ? fxOut : matteOut;
            glBindFramebuffer(GL_FRAMEBUFFER, o.fbo);
            glViewport(0, 0, fbw, fbh);
            glClearColor(0, 0, 0, 0);
            glClear(GL_COLOR_BUFFER_BIT);
            in.matte     = pass;
            in.windowTex = pass == 0 ? winTex : matteTex;
            in.alpha     = 1.f;
            fx.draw(kind, in);
        }
        in.windowTex = winTex;
        in.matte     = 0;
    };
    auto composite = [&]() {
        if (!openFx) return;
        glBindFramebuffer(GL_FRAMEBUFFER, main.fbo);
        glViewport(0, 0, fbw, fbh);
        glEnable(GL_BLEND);
        glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);
        glUseProgram(compProg);
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, fxOut.tex);
        glActiveTexture(GL_TEXTURE1);
        glBindTexture(GL_TEXTURE_2D, matteOut.tex);
        glActiveTexture(GL_TEXTURE2);
        glBindTexture(GL_TEXTURE_2D, blurA.tex);
        glActiveTexture(GL_TEXTURE0);
        glUniform1i(glGetUniformLocation(compProg, "fx"), 0);
        glUniform1i(glGetUniformLocation(compProg, "matte"), 1);
        glUniform1i(glGetUniformLocation(compProg, "blur"), 2);
        glUniform2f(glGetUniformLocation(compProg, "size"), (float)fbw, (float)fbh);
        glUniform1i(glGetUniformLocation(compProg, "glass"), glass && bgTex ? 1 : 0);
        fullscreen(compProg);
    };
    auto renderFrame = [&](float progress) {
        drawBg(main.fbo);
        effectWork(progress);
        composite();
    };

    if (bench) {
        // GPU time of the effect's own work per frame (GL_EXT_disjoint_timer_query), and CPU+GPU wall time.
        auto genQ   = (PFNGLGENQUERIESEXTPROC)eglGetProcAddress("glGenQueriesEXT");
        auto beginQ = (PFNGLBEGINQUERYEXTPROC)eglGetProcAddress("glBeginQueryEXT");
        auto endQ   = (PFNGLENDQUERYEXTPROC)eglGetProcAddress("glEndQueryEXT");
        auto getQ   = (PFNGLGETQUERYOBJECTUI64VEXTPROC)eglGetProcAddress("glGetQueryObjectui64vEXT");
        const char* exts = (const char*)glGetString(GL_EXTENSIONS);
        const bool  haveTQ = genQ && beginQ && endQ && getQ && exts && strstr(exts, "GL_EXT_disjoint_timer_query");
        GLuint      q = 0;
        if (haveTQ) genQ(1, &q);
        const char* label = kind == drip::Kind::BURN ? "all" : effect.c_str();
        double gsum = 0, gworst = 0, wsum = 0, wworst = 0;
        int    samples = 0;
        double bestSum = 0., bestPeak = 0.;
        printf("renderer: %s\n", glGetString(GL_RENDERER));
        std::vector<float> ps = kind == drip::Kind::BURN ? std::vector<float>{0.15f, 0.35f, 0.55f, 0.75f}
                                                         : std::vector<float>{0.1f, 0.25f, 0.4f, 0.55f, 0.7f, 0.85f};
        if (kind == drip::Kind::SLIME)
            ps = {.10f, .25f, .40f, .421f, .49f, .55f, .63f, .70f, .75f, .85f, .93f};
        const char* benchAt = std::getenv("DRIP_BENCH_AT");
        if (benchAt && *benchAt) {
            ps.clear();
            for (const char* c = benchAt; *c;) {
                char* end = nullptr;
                const float value = std::strtof(c,&end);
                if (end == c || !(value >= 0.f && value <= 1.f) || (*end && *end != ',') ||
                    (*end == ',' && !end[1])) {
                    fprintf(stderr,"DRIP_BENCH_AT expects comma-separated progress values from 0 to 1\n");
                    return 1;
                }
                ps.push_back(value);
                c = *end == ',' ? end+1 : end;
            }
        } else benchAt = nullptr;
        for (float p : ps) {
            renderFrame(p);
            glFinish();
            double best = 1e9, pointSum = 0.;
            for (int r = 0; r < 15; r++) {
                drawBg(main.fbo);
                glFinish();
                auto t0 = std::chrono::steady_clock::now();
                if (haveTQ) beginQ(GL_TIME_ELAPSED_EXT, q);
                effectWork(p);
                if (haveTQ) endQ(GL_TIME_ELAPSED_EXT);
                glFinish();
                const double wall = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
                GLuint64 ns = 0;
                if (haveTQ) getQ(q, GL_QUERY_RESULT_EXT, &ns);
                const double g = ns / 1e6;
                best = std::min(best, g);
                gsum += g;
                pointSum += g;
                wsum += wall;
                gworst = std::max(gworst, g);
                wworst = std::max(wworst, wall);
                samples++;
            }
            if (kind == drip::Kind::SLIME && haveTQ)
                printf("slime p=%.3f GPU mean %.2f ms best %.2f ms\n", p, pointSum / 15., best);
            bestSum += best;
            bestPeak = std::max(bestPeak, best);
            if (benchAt) printf("point %.3f: fastest %.2f ms\n",p,best);
        }
        printf("bench %-10s fire %-8s box %gx%g @%g q%.1f: GPU %s avg %.2f ms worst %.2f ms | wall avg %.2f worst %.2f ms%s\n", label, fire.c_str(), box[2],
               box[3], scale, quality, haveTQ ? "(timer query)" : "(n/a)", gsum / samples, gworst, wsum / samples, wworst,
               openFx ? (glass ? " [content+matte transforms]" : " [content transform]") : "");
        if (haveTQ)
            printf("whole effect, fastest of 15 per point: mean %.2f ms, slowest point %.2f ms\n",
                   bestSum / ps.size(), bestPeak);
        if (openFx && haveTQ) { // where the time goes: average GPU ms per part over the same progress points
            // fastest of 15 per-frame samples, summed over the progress points: robust against other GPU users
            auto part = [&](int what) { // 0 clears, 1 surface (content, no particles), 2 content, 3 matte
                double sum = 0;
                int    n   = 0;
                if (kind == drip::Kind::SLIME)
            ps = {.10f, .25f, .40f, .421f, .49f, .55f, .63f, .70f, .75f, .85f, .93f};
        for (float p : ps) {
                    in.progress = p;
                    in.time     = p * duration;
                    std::vector<double> v;
                    for (int r = 0; r < 15; r++) {
                        beginQ(GL_TIME_ELAPSED_EXT, q);
                        for (int pass = 0; pass < 2; pass++) {
                            if (what != 0 && (pass == 1) != (what == 3)) continue;
                            SFB& o = pass == 0 ? fxOut : matteOut;
                            glBindFramebuffer(GL_FRAMEBUFFER, o.fbo);
                            glViewport(0, 0, fbw, fbh);
                            glClearColor(0, 0, 0, 0);
                            glClear(GL_COLOR_BUFFER_BIT);
                            if (what == 0) continue;
                            in.matte          = pass;
                            in.windowTex      = pass == 0 ? winTex : matteTex;
                            fx.benchParticles = what != 1;
                            fx.draw(kind, in);
                        }
                        endQ(GL_TIME_ELAPSED_EXT);
                        glFinish();
                        GLuint64 ns = 0;
                        getQ(q, GL_QUERY_RESULT_EXT, &ns);
                        v.push_back(ns / 1e6);
                    }
                    // the fastest sample: other GPU clients preempting us only ever add time
                    sum += *std::min_element(v.begin(), v.end());
                    n++;
                }
                fx.benchParticles = true;
                in.matte          = 0;
                in.windowTex      = winTex;
                return sum / std::max(n, 1);
            };
            const double CL = part(0), SU = part(1), CO = part(2), MA = part(3);
            printf("parts %-10s box %gx%g (fastest of 15 per point): clears %.2f | content %.2f (surface %.2f, particles %.2f, one clear incl.) | matte %.2f (one clear incl.) | total %.2f\n", label,
                   box[2], box[3], CL, CO, SU, CO - SU, MA, CO + MA);
        }
        return 0;
    }

    std::vector<unsigned char> px((size_t)fbw * fbh * 4), row((size_t)fbw * 4);
    int                        count = !moments.empty() ? int(moments.size()) : single >= 0 ? 1 : frames;
    for (int f = 0; f < count; f++) {
        float p = !moments.empty() ? moments[f] : single >= 0 ? single : (count == 1 ? 0.5f : (float)f / (count - 1));
        renderFrame(p);
        glBindFramebuffer(GL_FRAMEBUFFER, main.fbo);
        glReadPixels(0, 0, fbw, fbh, GL_RGBA, GL_UNSIGNED_BYTE, px.data());
        for (int y = 0; y < fbh / 2; y++) {  // flip to top-down
            memcpy(row.data(), &px[(size_t)y * fbw * 4], row.size());
            memcpy(&px[(size_t)y * fbw * 4], &px[(size_t)(fbh - 1 - y) * fbw * 4], row.size());
            memcpy(&px[(size_t)(fbh - 1 - y) * fbw * 4], row.data(), row.size());
        }
        char path[512];
        snprintf(path, sizeof path, "%s/frame_%03d.rgba", outDir.c_str(), f);
        FILE* o = fopen(path, "wb");
        fwrite(px.data(), 1, px.size(), o);
        fclose(o);
    }
    GLenum e = glGetError();
    if (e != GL_NO_ERROR) fprintf(stderr, "GL error 0x%x\n", e);
    fx.destroy();
    return 0;
}
