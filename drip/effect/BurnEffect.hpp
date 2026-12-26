// hypr-burn: window-close "infernal contract" burn effect.
// This header is the CONTRACT between the Hyprland adapter (plugin/) and the effect (effect/).
// The effect knows nothing about Hyprland: it only needs a current GLES 3.x context, a texture,
// and the numbers below. The adapter fills FrameInput from Hyprland state each frame.
#pragma once

#include "SmokeTheme.hpp"

#include <GLES3/gl3.h>
#include <string>

namespace burn {

inline constexpr int kFireVariants = 5;

struct FrameInput {
    GLuint windowTex = 0;        // premultiplied RGBA snapshot of the closing window
    float  texUV[9] = {1,0,0, 0,1,0, 0,0,1};       // mat3, column-major: window-local uv (0..1, origin TOP-LEFT) -> texture coords
    float  projection[9] = {1,0,0, 0,1,0, 0,0,1};  // mat3, column-major: framebuffer pixels (origin TOP-LEFT, y down) -> clip space (xy)
    float  fbSize[2] = {0, 0};   // size of the framebuffer being drawn into, in pixels
    float  box[4] = {0, 0, 0, 0};// window rectangle in framebuffer pixels: x, y, w, h (top-left origin)
    float  scale = 1.f;          // monitor scale (logical -> framebuffer pixels); size things in logical px * scale
    float  progress = 0.f;       // 0..1 over the whole effect (linear; passes apply their own easing)
    float  time = 0.f;           // seconds since the effect started (for flicker/animation)
    float  seed = 0.f;           // per-window random value in [0,1) - makes every burn different
    float  alpha = 1.f;          // overall window opacity multiplier (window rules / inactive opacity)

    // ---- drip additions (optional; the burn uses its fire variant and color stops)
    int    fire = 0;             // burn colors: 0 inferno, 1 spirit, 2 hellfire, 3 cycling palette, 4 hand-picked ramp
    int    paletteN = 7;         // sRGB stops (2..8); defaults to the fixed Rainbow
    float  palette[8][3] = {{1.f, 0.271f, 0.271f}, {1.f, 0.573f, 0.169f}, {1.f, 0.875f, 0.267f}, {0.271f, 0.855f, 0.447f},
                            {0.220f, 0.851f, 0.871f}, {0.318f, 0.522f, 1.f}, {0.714f, 0.412f, 1.f}, {1.f, 1.f, 1.f}};
    drip::SmokeTheme smokeTheme;  // deck muted, surface, and accent for Smoke
    float  radius = 0.f;         // window corner radius in fb px (drop-ins draw the window's rounded-rect shape)
    float  roundPower = 2.f;     // corner superellipse exponent (Hyprland decoration:rounding_power)
    float  quality = 1.f;        // 1 = full-send, ~0.5 = chill (fewer particles, cheaper variants)
    float  scanlines = 1.f;      // house-style CRT scanlines on portal's ring / glitch-out's power-off (0 = off)
    int    matte = 0;            // drop-ins: 1 = this call transforms Hyprland's blur alpha matte (red = blur amount)
    float  outRect[4] = {0, 0, 0, 0}; // drop-ins: area to fill (fb px); w = 0 -> effectBounds()
    float  slashAngle = .4f;    // Slime knife heading in radians
    int    combo = 1;
    float  impact[2] = {.47f,.46f}; // Shatter contact in snapshot UV; Pour, Nightcap: where the light comes from or goes to
    bool   plainKnit = false;       // Unravel, Pour, Nightcap: the same calm version every time
    bool   caught = false;          // Unravel: the pointer is on the window, at impact
    bool   pulled = false;          // Unravel: and was moving along slashAngle
    float  frame[4] = {0, 0, 0, 0}; // Eclipse: border and shadow inside `box` around the window itself (fb px: left, top, right, bottom)
    bool   quietSilk = false;       // Silk, Sleeve: one calm pull, the same every time
    bool   pointed = false;         // Silk, Sleeve: point says where the silk comes from and goes to,
    float  point[2] = {0, 0};       // in logical px from the window's top left corner
    bool   exact = false;           // wait for a simulation instead of drawing without it (the offscreen harness)
    float  cameraAngle = 0.f;      // Shatter preview yaw, in degrees
    float  force = .5f;            // Shatter: calm 0, punchy .5, violent 1
    bool   shatterReducedMotion = false;
    bool   captureSlimeBackdrop = false;
    GLuint backTex = 0;          // optional: what is behind the window (premultiplied), for refraction (liquid)
    float  backUV[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1}; // mat3: fb px -> backTex coords
};

// Everything a pass may draw must stay inside this rectangle (framebuffer px: x, y, w, h).
// The adapter damages exactly this area every frame while the effect runs.
void effectBounds(const FrameInput& in, float out[4]);

class SurfacePass;
class FlamesPass;
class ParticlesPass;

class BurnEffect {
  public:
    BurnEffect();
    ~BurnEffect();
    // Compile shaders/create buffers. Requires a current GLES 3.x context. Returns false + err on failure.
    bool init(std::string& err);
    // Free GL objects. Requires the same context to be current.
    void destroy();
    // Build the programs of fire color variant `fire` (0 inferno is built by init). Cheap if already built.
    // Returns false (variant unusable, draw() falls back to inferno) if a shader fails.
    bool prepareFire(int fire, std::string& err);
    bool hasFire(int fire) const;
    // Draw one frame into the currently bound framebuffer. Viewport must already cover the full
    // framebuffer (0,0,fbSize). Uses premultiplied-alpha blending. Does NOT restore GL state:
    // the caller (adapter / harness) is responsible for saving and restoring whatever it needs.
    void draw(const FrameInput& in);

    // Per-pass toggles for debugging in the harness.
    bool enableSurface = true, enableFlames = true, enableParticles = true;

  private:
    SurfacePass*   m_surface   = nullptr;
    FlamesPass*    m_flames    = nullptr;
    ParticlesPass* m_particles = nullptr;
    bool           m_ready     = false;
};

} // namespace burn
