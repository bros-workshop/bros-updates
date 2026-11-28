// BrOS Arcade: tiny synthesized sound (off by default, quiet when on). SPDX-License-Identifier: MIT
#include "sfx.h"
#include <SDL3/SDL.h>
#include <math.h>
#include <stdlib.h>

#define RATE 48000
static SDL_AudioStream *g_stream;
static float g_gain;

bool sfx_open(int volume) {
    if (g_stream) { sfx_volume(volume); return true; }
    if (!SDL_InitSubSystem(SDL_INIT_AUDIO)) return false;
    SDL_AudioSpec spec = {SDL_AUDIO_F32, 1, RATE};
    g_stream = SDL_OpenAudioDeviceStream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK, &spec, NULL, NULL);
    if (!g_stream) return false;
    SDL_ResumeAudioStreamDevice(g_stream);
    sfx_volume(volume);
    return true;
}

void sfx_close(void) {
    if (!g_stream) return;
    SDL_DestroyAudioStream(g_stream);
    g_stream = NULL;
    SDL_QuitSubSystem(SDL_INIT_AUDIO);
}

// volume 1..5 → a deliberately low ceiling (an earlier HyprBro sound was "too loud")
void sfx_volume(int volume) { g_gain = 0.018f * (float)(volume < 1 ? 1 : volume > 5 ? 5 : volume); }

// a short tone: f0 → f1 glide, soft attack, exponential tail; wave 0 sine, 1 triangle, 2 noise-ish
static void tone(float f0, float f1, float dur, int wave, float amp) {
    if (!g_stream) return;
    int n = (int)(dur * RATE);
    if (n <= 0 || n > RATE) return;
    if (SDL_GetAudioStreamQueued(g_stream) > (int)(RATE * sizeof(float) / 4)) return;   // never pile up
    float *buf = malloc(sizeof(float) * (size_t)n);
    double ph = 0;
    uint32_t seed = 22222;
    for (int i = 0; i < n; i++) {
        float t = (float)i / RATE, k = (float)i / (float)n;
        float f = f0 + (f1 - f0) * k;
        ph += 2 * M_PI * f / RATE;
        float s;
        if (wave == 0) s = sinf((float)ph);
        else if (wave == 1) s = (float)(2.0 / M_PI * asin(sin(ph)));
        else { seed = seed * 1664525u + 1013904223u; s = ((seed >> 9) / (float)(1 << 23) - 1.0f) * 0.6f + 0.4f * sinf((float)ph); }
        float env = fminf(t / 0.004f, 1.0f) * expf(-k * 4.5f);
        buf[i] = s * env * amp * g_gain;
    }
    SDL_PutAudioStreamData(g_stream, buf, (int)(sizeof(float) * (size_t)n));
    free(buf);
}

void sfx_play(int kind) {
    switch (kind) {
    case SFX_EAT: tone(660, 990, 0.07f, 0, 1.0f); break;
    case SFX_BONUS: tone(520, 1560, 0.22f, 1, 0.9f); break;
    case SFX_DIE: tone(220, 55, 0.45f, 2, 1.0f); break;
    case SFX_MOVE: tone(440, 440, 0.03f, 0, 0.4f); break;
    case SFX_SELECT: tone(880, 1320, 0.06f, 0, 0.6f); break;
    case SFX_BACK: tone(660, 440, 0.06f, 0, 0.5f); break;
    case SFX_POWER: tone(300, 1200, 0.35f, 1, 0.9f); break;
    case SFX_HIT: tone(520, 520, 0.035f, 1, 0.6f); break;
    case SFX_BREAK: tone(900, 300, 0.09f, 2, 0.7f); break;
    case SFX_FLIP: tone(400, 800, 0.18f, 0, 0.7f); break;
    case SFX_LEVEL: tone(523, 1046, 0.4f, 1, 0.8f); break;
    default: break;
    }
}
