// Orchestration + shared GL helpers. Owned by the integrator; pass authors should not need to edit it.
#include "Pass.hpp"

#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <string_view>
#include <unistd.h>
#include <string>
#include <vector>

namespace burn {

void effectBounds(const FrameInput& in, float out[4]) {
    // Window box expanded: flames, smoke and embers rise far above, spill sideways, a little below.
    const float x = in.box[0], y = in.box[1], w = in.box[2], h = in.box[3];
    const float padX = 0.20f * w + 60.f * in.scale;
    const float padTop = 0.85f * h + 160.f * in.scale;
    const float padBottom = 0.08f * h + 30.f * in.scale;
    float l = x - padX, t = y - padTop, r = x + w + padX, b = y + h + padBottom;
    // clamp to framebuffer
    if (l < 0) l = 0;
    if (t < 0) t = 0;
    if (r > in.fbSize[0]) r = in.fbSize[0];
    if (b > in.fbSize[1]) b = in.fbSize[1];
    out[0] = l;
    out[1] = t;
    out[2] = r > l ? r - l : 0;
    out[3] = b > t ? b - t : 0;
}

std::string fireDefines(int fire) {
    const int f = fireIndex(fire);
    return f == 0 ? std::string() : "#define DRIP_FIRE " + std::to_string(f) + "\n";
}

static GLuint s_vao = 0, s_vbo = 0;

GLuint quadVAO() {
    if (!s_vao) {
        static const float corners[] = {0, 0, 1, 0, 0, 1, 1, 1};
        glGenVertexArrays(1, &s_vao);
        glBindVertexArray(s_vao);
        glGenBuffers(1, &s_vbo);
        glBindBuffer(GL_ARRAY_BUFFER, s_vbo);
        glBufferData(GL_ARRAY_BUFFER, sizeof corners, corners, GL_STATIC_DRAW);
        glEnableVertexAttribArray(0);
        glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 0, nullptr);
        glBindVertexArray(0);
    }
    return s_vao;
}

// Expand `#include "file.glsl"` lines (one level deep is enough; nested includes also work up to 4).
static bool expandIncludes(const std::string& src, std::string& out, std::string& err, int depth = 0) {
    if (depth > 4) {
        err = "#include nesting too deep";
        return false;
    }
    size_t pos = 0;
    while (pos < src.size()) {
        size_t eol = src.find('\n', pos);
        if (eol == std::string::npos) eol = src.size();
        std::string line = src.substr(pos, eol - pos);
        size_t k = line.find_first_not_of(" \t");
        if (k != std::string::npos && line.compare(k, 8, "#include") == 0) {
            size_t a = line.find('"', k), b = a == std::string::npos ? a : line.find('"', a + 1);
            if (b == std::string::npos) {
                err = "bad #include line: " + line;
                return false;
            }
            std::string inc = line.substr(a + 1, b - a - 1);
            const char* s = shaderSource(inc.c_str());
            if (!s) {
                err = "missing #include file: " + inc;
                return false;
            }
            if (!expandIncludes(s, out, err, depth + 1)) return false;
            out += "\n";
        } else {
            out += line;
            out += "\n";
        }
        pos = eol + 1;
    }
    return true;
}

static bool stageSource(const char* name, const std::string& defines, std::string& source, std::string& err) {
    const char* common = shaderSource("common.glsl");
    const char* raw = shaderSource(name);
    if (!common || !raw) {
        err = std::string("missing shader source: ") + (raw ? "common.glsl" : name);
        return false;
    }
    std::string body;
    if (!expandIncludes(raw, body, err)) {
        err = std::string(name) + ": " + err;
        return false;
    }
    source = "#version 300 es\n" + defines + common + "\n" + body;
    return true;
}

static GLuint compileStage(GLenum type, const char* name, const std::string& source, std::string& err) {
    const char* data = source.c_str();
    GLuint shader = glCreateShader(type);
    glShaderSource(shader, 1, &data, nullptr);
    glCompileShader(shader);
    GLint ok = 0;
    glGetShaderiv(shader, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        char log[4096] = {};
        glGetShaderInfoLog(shader, sizeof log, nullptr, log);
        err = std::string(name) + ": " + log;
        glDeleteShader(shader);
        return 0;
    }
    return shader;
}

namespace {
    constexpr GLint maxProgramBinary = 8 * 1024 * 1024;
    struct ProgramBinaryHeader {
        uint64_t fingerprint = 0;
        uint32_t format = 0;
        uint32_t size = 0;
    };

    uint64_t hashBytes(uint64_t hash, std::string_view value) {
        for (const unsigned char c : value)
            hash = (hash ^ c) * 1099511628211ULL;
        return (hash ^ 0xff) * 1099511628211ULL;
    }

    constexpr uint64_t hashOffset = 14695981039346656037ULL;

    std::filesystem::path fireCache(const char* vertex, const char* fragment, const std::string& defines) {
        GLint formats = 0;
        glGetIntegerv(GL_NUM_PROGRAM_BINARY_FORMATS, &formats);
        if (formats < 1)
            return {};
        std::filesystem::path dir;
        if (const char* cache = std::getenv("XDG_CACHE_HOME"); cache && cache[0] == '/')
            dir = cache;
        else if (const char* home = std::getenv("HOME"); home && home[0] == '/')
            dir = std::filesystem::path(home) / ".cache";
        else
            return {};
        dir /= "hyprbro/drip/programs-v1";
        // Keep software previews from replacing the hardware compositor's
        // cache. A driver update invalidates the header in the same slot.
        uint64_t renderer = hashOffset;
        for (const GLenum id : {GL_VENDOR, GL_RENDERER})
            if (const auto* value = glGetString(id))
                renderer = hashBytes(renderer, reinterpret_cast<const char*>(value));
        const char variant = defines.empty() ? '0' : defines[defines.size() - 2];
        return dir / (std::to_string(renderer) + "-" + vertex + "-" + fragment + "-" + variant + ".bin");
    }

    uint64_t fingerprint(const std::string& vertex, const std::string& fragment) {
        uint64_t hash = hashOffset;
        for (const GLenum id : {GL_VENDOR, GL_RENDERER, GL_VERSION, GL_SHADING_LANGUAGE_VERSION}) {
            if (const auto* value = glGetString(id))
                hash = hashBytes(hash, reinterpret_cast<const char*>(value));
        }
        return hashBytes(hashBytes(hash, vertex), fragment);
    }

    GLuint readProgram(const std::filesystem::path& path, uint64_t key) {
        std::error_code error;
        if (!std::filesystem::is_regular_file(path, error))
            return 0;
        const auto size = std::filesystem::file_size(path, error);
        if (error || size <= sizeof(ProgramBinaryHeader) || size > sizeof(ProgramBinaryHeader) + maxProgramBinary)
            return 0;
        std::ifstream input(path, std::ios::binary);
        ProgramBinaryHeader header;
        if (!input.read(reinterpret_cast<char*>(&header), sizeof header) || header.fingerprint != key ||
            header.size != size - sizeof header)
            return 0;
        std::vector<char> binary(header.size);
        if (!input.read(binary.data(), binary.size()))
            return 0;
        GLuint program = glCreateProgram();
        glProgramBinary(program, header.format, binary.data(), binary.size());
        GLint linked = 0;
        glGetProgramiv(program, GL_LINK_STATUS, &linked);
        if (linked)
            return program;
        glDeleteProgram(program);
        glGetError(); // an unreadable binary is a cache miss
        return 0;
    }

    void cacheProgram(const std::filesystem::path& path, uint64_t key, GLuint program) {
        GLint capacity = 0;
        glGetProgramiv(program, GL_PROGRAM_BINARY_LENGTH, &capacity);
        if (capacity <= 0 || capacity > maxProgramBinary)
            return;
        std::vector<char> binary(capacity);
        GLenum format = 0;
        GLsizei size = 0;
        glGetProgramBinary(program, capacity, &size, &format, binary.data());
        if (size <= 0)
            return;
        std::error_code error;
        std::filesystem::create_directories(path.parent_path(), error);
        if (error)
            return;
        auto temp = path.string() + ".XXXXXX";
        const int fd = mkstemp(temp.data()); // also lets Studio and the compositor safely share the cache
        if (fd < 0)
            return;
        FILE* output = fdopen(fd, "wb");
        if (output) {
            const ProgramBinaryHeader header{key, format, static_cast<uint32_t>(size)};
            const bool written = fwrite(&header, sizeof header, 1, output) == 1 &&
                                 fwrite(binary.data(), 1, size, output) == static_cast<size_t>(size);
            if (fclose(output) == 0 && written)
                std::filesystem::rename(temp, path, error);
        } else {
            close(fd);
        }
        std::filesystem::remove(temp, error);
    }
}

GLuint buildProgram(const char* vertName, const char* fragName, std::string& err, const std::string& defines) {
    std::string vertex, fragment;
    if (!stageSource(vertName, defines, vertex, err) || !stageSource(fragName, defines, fragment, err))
        return 0;
    // Inferno supplies the default program for each Burn pass. Other effects
    // also use this builder, but keep their existing driver-managed caching.
    const bool burn = !defines.empty() || std::string_view(fragName) == "surface.frag" ||
                      std::string_view(fragName) == "flames_back.frag" || std::string_view(fragName) == "flames_front.frag" ||
                      std::string_view(fragName) == "particles.frag";
    const auto cache = burn ? fireCache(vertName, fragName, defines) : std::filesystem::path{};
    const auto key = cache.empty() ? 0 : fingerprint(vertex, fragment);
    if (!cache.empty())
        if (const GLuint program = readProgram(cache, key))
            return program;

    GLuint vs = compileStage(GL_VERTEX_SHADER, vertName, vertex, err);
    if (!vs) return 0;
    GLuint fs = compileStage(GL_FRAGMENT_SHADER, fragName, fragment, err);
    if (!fs) {
        glDeleteShader(vs);
        return 0;
    }
    GLuint program = glCreateProgram();
    if (!cache.empty())
        glProgramParameteri(program, GL_PROGRAM_BINARY_RETRIEVABLE_HINT, GL_TRUE);
    glAttachShader(program, vs);
    glAttachShader(program, fs);
    glBindAttribLocation(program, 0, "aCorner");
    glLinkProgram(program);
    glDeleteShader(vs);
    glDeleteShader(fs);
    GLint ok = 0;
    glGetProgramiv(program, GL_LINK_STATUS, &ok);
    if (!ok) {
        char log[4096] = {};
        glGetProgramInfoLog(program, sizeof log, nullptr, log);
        err = std::string(vertName) + "+" + fragName + " link: " + log;
        glDeleteProgram(program);
        return 0;
    }
    if (!cache.empty())
        cacheProgram(cache, key, program);
    return program;
}

void setCommonUniforms(GLuint prog, const FrameInput& in) {
    glUseProgram(prog);
    GLint l;
    if ((l = glGetUniformLocation(prog, "uProjection")) >= 0) glUniformMatrix3fv(l, 1, GL_FALSE, in.projection);
    if ((l = glGetUniformLocation(prog, "uTexUV")) >= 0) glUniformMatrix3fv(l, 1, GL_FALSE, in.texUV);
    if ((l = glGetUniformLocation(prog, "uBox")) >= 0) glUniform4fv(l, 1, in.box);
    if ((l = glGetUniformLocation(prog, "uFbSize")) >= 0) glUniform2fv(l, 1, in.fbSize);
    if ((l = glGetUniformLocation(prog, "uProgress")) >= 0) glUniform1f(l, in.progress);
    if ((l = glGetUniformLocation(prog, "uTime")) >= 0) glUniform1f(l, in.time);
    if ((l = glGetUniformLocation(prog, "uSeed")) >= 0) glUniform1f(l, in.seed);
    if ((l = glGetUniformLocation(prog, "uAlpha")) >= 0) glUniform1f(l, in.alpha);
    if ((l = glGetUniformLocation(prog, "uScale")) >= 0) glUniform1f(l, in.scale);
    float bounds[4];
    effectBounds(in, bounds);
    if ((l = glGetUniformLocation(prog, "uBounds")) >= 0) glUniform4fv(l, 1, bounds);
    if ((l = glGetUniformLocation(prog, "uWindow")) >= 0) glUniform1i(l, 0);
    if ((l = glGetUniformLocation(prog, "uPaletteN")) >= 0) glUniform1i(l, in.paletteN < 2 ? 2 : (in.paletteN > 8 ? 8 : in.paletteN));
    if ((l = glGetUniformLocation(prog, "uPalette")) >= 0) glUniform3fv(l, 8, &in.palette[0][0]);
    glActiveTexture(GL_TEXTURE0);
    glBindTexture(GL_TEXTURE_2D, in.windowTex);
}

void drawRect(GLuint prog, const float rect[4]) {
    GLint l = glGetUniformLocation(prog, "uRect");
    if (l >= 0) glUniform4fv(l, 1, rect);
    glBindVertexArray(quadVAO());
    glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
}

BurnEffect::BurnEffect() : m_surface(new SurfacePass), m_flames(new FlamesPass), m_particles(new ParticlesPass) {}

BurnEffect::~BurnEffect() {
    delete m_surface;
    delete m_flames;
    delete m_particles;
}

// A pass that fails to build is disabled (and reported in err) instead of failing the whole
// effect. init() returns false only if the surface pass fails, since without it nothing burns.
bool BurnEffect::init(std::string& err) {
    if (m_ready) return true;
    quadVAO();
    std::string e;
    if (!m_surface->init(e)) {
        err = "surface pass: " + e;
        return false;
    }
    e.clear();
    if (!m_flames->init(e)) {
        err += "flames pass disabled: " + e + "\n";
        m_flames->destroy();
        enableFlames = false;
    }
    e.clear();
    if (!m_particles->init(e)) {
        err += "particles pass disabled: " + e + "\n";
        m_particles->destroy();
        enableParticles = false;
    }
    m_ready = true;
    return true;
}

bool BurnEffect::prepareFire(int fire, std::string& err) {
    if (!m_ready) return false;
    const int f = fireIndex(fire);
    if (f == 0 || hasFire(f)) return true;
    std::string e;
    bool ok = m_surface->init(e, f);
    if (ok && enableFlames) ok = m_flames->init(e, f);
    if (ok && enableParticles) ok = m_particles->init(e, f);
    if (!ok) err = "fire variant " + std::to_string(f) + ": " + e;
    return ok;
}

bool BurnEffect::hasFire(int fire) const {
    const int f = fireIndex(fire);
    return m_surface->has(f) && (!enableFlames || m_flames->has(f)) && (!enableParticles || m_particles->has(f));
}

void BurnEffect::destroy() {
    if (!m_ready) return;
    m_surface->destroy();
    m_flames->destroy();
    m_particles->destroy();
    if (s_vbo) glDeleteBuffers(1, &s_vbo);
    if (s_vao) glDeleteVertexArrays(1, &s_vao);
    s_vbo = s_vao = 0;
    m_ready = false;
}

void BurnEffect::draw(const FrameInput& inRaw) {
    if (!m_ready || inRaw.box[2] <= 1 || inRaw.box[3] <= 1) return;
    FrameInput in = inRaw;
    if (!hasFire(in.fire)) in.fire = 0;  // variant not built (or failed): the default look
    glEnable(GL_BLEND);
    glBlendEquation(GL_FUNC_ADD);
    glBlendFunc(GL_ONE, GL_ONE_MINUS_SRC_ALPHA);  // premultiplied; output alpha 0 = additive light
    glDisable(GL_DEPTH_TEST);
    glDisable(GL_CULL_FACE);
    // Everything stays inside effectBounds (scissor enforces it so damage tracking stays correct).
    float b[4];
    effectBounds(in, b);
    glEnable(GL_SCISSOR_TEST);
    // Scissor is in GL window coordinates (origin bottom-left of the framebuffer). The adapter may
    // render upside down; we derive the rect through the projection to stay correct either way.
    {
        auto toWin = [&](float px, float py, float& wx, float& wy) {
            const float* m = in.projection;  // column-major mat3
            float cx = m[0] * px + m[3] * py + m[6];
            float cy = m[1] * px + m[4] * py + m[7];
            wx = (cx * 0.5f + 0.5f) * in.fbSize[0];
            wy = (cy * 0.5f + 0.5f) * in.fbSize[1];
        };
        float x0, y0, x1, y1;
        toWin(b[0], b[1], x0, y0);
        toWin(b[0] + b[2], b[1] + b[3], x1, y1);
        float lx = x0 < x1 ? x0 : x1, ly = y0 < y1 ? y0 : y1;
        float hx = x0 < x1 ? x1 : x0, hy = y0 < y1 ? y1 : y0;
        glScissor((GLint)lx, (GLint)ly, (GLsizei)(hx - lx + 1), (GLsizei)(hy - ly + 1));
    }
    if (enableSurface) m_surface->draw(in);
    if (enableFlames) m_flames->drawBack(in);
    if (enableParticles) m_particles->draw(in);
    if (enableFlames) m_flames->drawFront(in);
    glDisable(GL_SCISSOR_TEST);
    glBindVertexArray(0);
}

} // namespace burn
