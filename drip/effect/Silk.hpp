// A window as a silk scarf: a real cloth, simulated once per run and played forward to close (sleeve) or backward to
// open (silk). Everything about a run follows from its seed, the window's size and the point it goes to, so any frame
// can be drawn alone. The cloth is worked out on a thread of its own that ends with the work.
#pragma once

#include "Effects.hpp"

#include <array>
#include <atomic>
#include <memory>
#include <thread>
#include <vector>

namespace drip {

enum class Trick : int {
    SLEEVE,   // one pull, straight up the sleeve
    CORNER,   // by a corner, like a flag
    FLOURISH, // a loop in the air on the way
    TWIRL,    // it winds into a rope as it goes
    KNOTS,    // small scarves tied to the last corner, one after another
    DOVE,     // rare: the last of the silk flies away (closing only)
    COUNT
};

inline constexpr float quietSilkSeed = .23f;

Trick trickOf(float seed, bool open, bool quiet);
// How long a run takes: the kind's own duration, times this.
float silkLength(float seed, bool open, bool quiet);

struct SilkRun {
    float size[2] = {}, from[2] = {}, to[2] = {}; // logical px, from the window's top left corner
    float seed = 0, seconds = 1;                  // seconds: of cloth, without the dust that settles after it
    bool  open = false, quiet = false;
    bool  operator==(const SilkRun&) const = default;
};
SilkRun silkRun(Kind k, const FrameInput& in);

// The cloth of one run. Pure CPU.
class SilkCloth {
  public:
    struct Sheet {
        int   nx = 0, ny = 0, row = 0, first = 0; // knots, knots kept a row (padded), where its knots start
        float w = 0, h = 0;              // logical px
        int   dye = 0;                   // 0 the window; then the small scarves
        float corner[2] = {};            // the corner they are caught by
    };
    static constexpr int   rate = 60;    // key frames a second
    static constexpr int   smallScarves = 4;

    explicit SilkCloth(const SilkRun& run);
    ~SilkCloth();
    SilkCloth(const SilkCloth&) = delete;
    SilkCloth& operator=(const SilkCloth&) = delete;

    void start();                         // on its own thread; right here if there is none to have
    void wait() const;                    // until every key frame is there (the offscreen harness)
    bool finished() const { return m_ready.load(std::memory_order_acquire) >= m_keys; }
    bool has(float seconds) const;        // is the cloth at that moment worked out yet
    // x, y, z and how far each knot is gone (1 = through the point), at any moment. Clamped to what there is.
    void at(float seconds, std::vector<float>& out) const;
    // Where the cloth is, seen from the front, from this moment on: left, top, right, bottom.
    void reach(float seconds, bool onward, float out[4]) const;
    float speed(float seconds) const;     // the fast part of the cloth, logical px a second
    float latest() const { return float(m_ready.load(std::memory_order_acquire) - 1) / rate; }
    float gone() const { return m_gone; } // when the last of it is through

    const SilkRun&            run() const { return m_run; }
    const std::vector<Sheet>& sheets() const { return m_sheets; }
    int                       knots() const { return m_knots; }
    // The eye: a little above the middle, this far away.
    static constexpr float distance = 1500.f;
    float eye[2] = {};

  private:
    void work(const std::stop_token& stop);
    void store(int key);

    struct Knots { std::vector<float> x, y, z, ox, oy, oz, rx, ry, far; } m_k;
    SilkRun                           m_run;
    std::vector<Sheet>                m_sheets;
    std::vector<float>                m_frames;      // keys x knots x 4
    std::vector<std::array<float, 4>> m_reach, m_onward, m_before;
    std::vector<float>                m_speed;
    int                               m_knots = 0, m_keys = 0;
    float                             m_length = 0, m_arrive = 0, m_gone = 0;
    std::atomic<int>                  m_ready = 0;
    std::jthread                      m_thread;
};

class SilkFx {
  public:
    bool init(std::string& err);
    void destroy();
    void draw(Kind k, const FrameInput& in, const float bounds[4], bool sparks);
    // Start on the cloth before the first frame asks for it.
    void prepare(Kind k, const FrameInput& in);
    bool holds() const { return m_canvas[0] || !m_cloths.empty(); }
    // Nothing is playing: give the memory back.
    void rest();

  private:
    std::shared_ptr<SilkCloth> cloth(const SilkRun& run);
    bool                       canvas(int w, int h);
    void                       freeCanvas();
    void sheets(const SilkCloth& cloth, const FrameInput& in, float seconds, const float bounds[4]);
    void edge(const FrameInput& in, float weight, bool outside, const float bounds[4]);
    void dove(const FrameInput& in, const SilkCloth& cloth, float clock);

    std::vector<std::shared_ptr<SilkCloth>> m_cloths;
    std::vector<float>                      m_now, m_upload;
    GLuint m_cloth = 0, m_lay = 0, m_glint = 0, m_dove = 0, m_vao = 0, m_knots = 0;
    GLuint m_fbo[4] = {}, m_tex[3] = {}, m_buf[2] = {}; // many samples, one, the sum of a few, a small one for the shadow
    int    m_canvas[2] = {}, m_samples = 0, m_knotSize[2] = {};
    bool   m_masks = false;
};

void silkBounds(Kind k, const FrameInput& in, float out[4]);

} // namespace drip
