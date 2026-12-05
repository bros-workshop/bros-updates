// FlamesPass - owner: flames pass author. Smoke behind particles, flames + hot glow in front.
//
// Both passes draw a coarse grid over effectBounds() instead of a single quad. The grid vertex
// shader (flames_grid.vert.glsl) does the expensive, low-frequency work: it marches igniteTime()
// taps down a turbulent streamline below each vertex to find the burning fuel feeding that point
// (flame envelope, hot core, light spill, smoke). The fragment shaders only add the high-frequency
// detail (tongues, flicker, wisps) from a small tileable noise texture, which is much cheaper than
// ALU noise on integrated GPUs. Everything stays a pure function of (position, seed, progress, time).
#include "../Pass.hpp"

#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <vector>

namespace burn {

namespace {

GLuint s_noiseTex = 0;  // 256x256 RGBA8 tileable fbm, 4 independent channels
GLuint s_gridVAO = 0;   // no attributes: the grid vertex shader works from gl_VertexID/gl_InstanceID

constexpr int kNoiseSize = 256;

uint32_t hashU(uint32_t x, uint32_t y, uint32_t s) {
    uint32_t h = x * 0x8da6b343u ^ y * 0xd8163841u ^ s * 0xcb1ab31fu;
    h ^= h >> 15;
    h *= 0x2c1b3c6du;
    h ^= h >> 12;
    h *= 0x297a2d39u;
    h ^= h >> 15;
    return h;
}

// One octave of tileable gradient noise on a period x period lattice, evaluated over the texture.
void addPerlinOctave(std::vector<float>& dst, int period, uint32_t seed, float amp) {
    std::vector<float> gx(period * period), gy(period * period);
    for (int j = 0; j < period; j++)
        for (int i = 0; i < period; i++) {
            float a = (hashU(i, j, seed) & 0xffffu) * (6.2831853f / 65536.f);
            gx[j * period + i] = std::cos(a);
            gy[j * period + i] = std::sin(a);
        }
    const float cell = (float)kNoiseSize / period;
    for (int y = 0; y < kNoiseSize; y++) {
        float fy = (y + 0.5f) / cell;
        int y0 = (int)fy;
        float ty = fy - y0;
        int y1 = (y0 + 1) % period;
        y0 %= period;
        float v = ty * ty * ty * (ty * (ty * 6.f - 15.f) + 10.f);
        for (int x = 0; x < kNoiseSize; x++) {
            float fx = (x + 0.5f) / cell;
            int x0 = (int)fx;
            float tx = fx - x0;
            int x1 = (x0 + 1) % period;
            x0 %= period;
            float u = tx * tx * tx * (tx * (tx * 6.f - 15.f) + 10.f);
            float n00 = gx[y0 * period + x0] * tx + gy[y0 * period + x0] * ty;
            float n10 = gx[y0 * period + x1] * (tx - 1.f) + gy[y0 * period + x1] * ty;
            float n01 = gx[y1 * period + x0] * tx + gy[y1 * period + x0] * (ty - 1.f);
            float n11 = gx[y1 * period + x1] * (tx - 1.f) + gy[y1 * period + x1] * (ty - 1.f);
            float a = n00 + (n10 - n00) * u, b = n01 + (n11 - n01) * u;
            dst[y * kNoiseSize + x] += amp * (a + (b - a) * v);
        }
    }
}

GLuint makeNoiseTexture() {
    std::vector<unsigned char> rgba(kNoiseSize * kNoiseSize * 4);
    std::vector<float> ch(kNoiseSize * kNoiseSize);
    for (int c = 0; c < 4; c++) {
        std::fill(ch.begin(), ch.end(), 0.f);
        // 3 octaves, base period 8 lattice cells per tile (32 texels per cell).
        addPerlinOctave(ch, 8, 101u + 7919u * c, 1.0f);
        addPerlinOctave(ch, 16, 202u + 7919u * c, 0.5f);
        addPerlinOctave(ch, 32, 303u + 7919u * c, 0.25f);
        double mean = 0, var = 0;
        for (float v : ch) mean += v;
        mean /= ch.size();
        for (float v : ch) var += (v - mean) * (v - mean);
        const float sd = (float)std::sqrt(var / ch.size());
        for (size_t i = 0; i < ch.size(); i++) {
            // +-2.5 sigma -> [0,1], ~uniform-ish distribution with soft tails
            float v = 0.5f + (ch[i] - (float)mean) / (5.f * sd);
            v = v < 0.f ? 0.f : (v > 1.f ? 1.f : v);
            rgba[i * 4 + c] = (unsigned char)(v * 255.f + 0.5f);
        }
    }
    GLuint t = 0;
    glGenTextures(1, &t);
    glBindTexture(GL_TEXTURE_2D, t);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, kNoiseSize, kNoiseSize, 0, GL_RGBA, GL_UNSIGNED_BYTE, rgba.data());
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_REPEAT);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_REPEAT);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR_MIPMAP_LINEAR);
    glGenerateMipmap(GL_TEXTURE_2D);
    glBindTexture(GL_TEXTURE_2D, 0);
    return t;
}

// Draw `prog` as a grid of roughly `targetCells` cells covering rect (fb px).
void drawGrid(GLuint prog, const float rect[4], float targetCells) {
    if (rect[2] < 1.f || rect[3] < 1.f) return;
    float cell = std::sqrt(rect[2] * rect[3] / targetCells);
    if (cell < 6.f) cell = 6.f;
    int cols = (int)std::ceil(rect[2] / cell), rows = (int)std::ceil(rect[3] / cell);
    if (cols < 1) cols = 1;
    if (rows < 1) rows = 1;
    GLint l;
    if ((l = glGetUniformLocation(prog, "uRect")) >= 0) glUniform4fv(l, 1, rect);
    if ((l = glGetUniformLocation(prog, "uGrid")) >= 0) glUniform2f(l, (float)cols, (float)rows);
    if ((l = glGetUniformLocation(prog, "uNoise")) >= 0) glUniform1i(l, 1);
    if ((l = glGetUniformLocation(prog, "uDebug")) >= 0) glUniform1i(l, 0);
    glActiveTexture(GL_TEXTURE1);
    glBindTexture(GL_TEXTURE_2D, s_noiseTex);
    glBindVertexArray(s_gridVAO);
    // one triangle strip per row of cells
    glDrawArraysInstanced(GL_TRIANGLE_STRIP, 0, 2 * (cols + 1), rows);
    glBindTexture(GL_TEXTURE_2D, 0);
    glActiveTexture(GL_TEXTURE0);
}

} // namespace

GLuint noiseTexture() { return s_noiseTex; }

bool FlamesPass::init(std::string& err, int fire) {
    const int f = fireIndex(fire);
    if (!m_progBack[f]) m_progBack[f] = buildProgram("flames_grid.vert.glsl", "flames_back.frag", err, fireDefines(fire));
    if (!m_progBack[f]) return false;
    if (!m_progFront[f]) m_progFront[f] = buildProgram("flames_grid.vert.glsl", "flames_front.frag", err, fireDefines(fire));
    if (!m_progFront[f]) return false;
    if (!s_noiseTex) s_noiseTex = makeNoiseTexture();
    if (!s_gridVAO) glGenVertexArrays(1, &s_gridVAO);
    return s_noiseTex != 0 && s_gridVAO != 0;
}

void FlamesPass::destroy() {
    for (int f = 0; f < kFireVariants; f++) {
        if (m_progBack[f]) glDeleteProgram(m_progBack[f]);
        if (m_progFront[f]) glDeleteProgram(m_progFront[f]);
        m_progBack[f] = m_progFront[f] = 0;
    }
    if (s_noiseTex) glDeleteTextures(1, &s_noiseTex);
    if (s_gridVAO) glDeleteVertexArrays(1, &s_gridVAO);
    s_noiseTex = s_gridVAO = 0;
}

void FlamesPass::drawBack(const FrameInput& in) {
    if (in.progress >= 1.f) return;
    float b[4];
    effectBounds(in, b);
    const GLuint prog = m_progBack[fireIndex(in.fire)];
    if (!prog) return;
    setCommonUniforms(prog, in);
    drawGrid(prog, b, 900.f);  // smoke is soft: a coarse grid is plenty
}

void FlamesPass::drawFront(const FrameInput& in) {
    if (in.progress >= 1.f) return;
    float b[4];
    effectBounds(in, b);
    const GLuint prog = m_progFront[fireIndex(in.fire)];
    if (!prog) return;
    setCommonUniforms(prog, in);
    drawGrid(prog, b, 3000.f);
}

} // namespace burn
