// BrOS Arcade: tiny synthesized sound (off by default, quiet when on). SPDX-License-Identifier: MIT
#include "sfx.h"
#include <SDL3/SDL.h>
#include <math.h>
#include <stdlib.h>

#define RATE 48000
static SDL_AudioStream *g_stream, *g_music;
static float g_gain;
static bool g_tour;

#include "player.h"
static SDL_AudioStream *g_handheld;
static float g_cartridge_gain;
static bool g_cartridge_failed;

bool sfx_handheld_failed(void) { return g_cartridge_failed; }

static void drop_handheld(void) {
    if (g_handheld) SDL_DestroyAudioStream(g_handheld);
    g_handheld = NULL;
}

// The emulator always drains both channels, even while muted. Never play queued sound on resume.
void sfx_handheld(const int16_t *stereo, int frames) {
    if (!stereo || !g_stream || g_cartridge_gain <= 0 || g_cartridge_failed) {
        drop_handheld();
        return;
    }
    if (!g_handheld) {
        SDL_AudioSpec spec = {SDL_AUDIO_S16, 2, PLAYER_RATE};
        g_handheld = SDL_OpenAudioDeviceStream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK, &spec, NULL, NULL);
        if (!g_handheld || !SDL_SetAudioStreamGain(g_handheld, g_cartridge_gain) ||
            !SDL_ResumeAudioStreamDevice(g_handheld)) goto failed;
    }
    // Limit latency after a slow frame or a temporarily unavailable audio device.
    int queued = SDL_GetAudioStreamQueued(g_handheld);
    if (queued < 0 || (queued > PLAYER_RATE * 4 / 10 && !SDL_ClearAudioStream(g_handheld)) ||
        !SDL_PutAudioStreamData(g_handheld, stereo, frames * 4)) goto failed;
    return;
failed:
    drop_handheld();
    g_cartridge_failed = true; // Retry on an explicit action, never every frame.
}

bool sfx_open(int volume) {
    g_cartridge_failed = false;
    if (g_stream) { sfx_volume(volume); return !g_cartridge_failed; }
    if (!SDL_InitSubSystem(SDL_INIT_AUDIO)) return false;
    SDL_AudioSpec spec = {SDL_AUDIO_F32, 1, RATE};
    g_stream = SDL_OpenAudioDeviceStream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK, &spec, NULL, NULL);
    if (!g_stream || !SDL_ResumeAudioStreamDevice(g_stream)) {
        if (g_stream) SDL_DestroyAudioStream(g_stream);
        g_stream = NULL;
        SDL_QuitSubSystem(SDL_INIT_AUDIO);
        return false;
    }
    sfx_volume(volume);
    return true;
}

void sfx_close(void) {
    if (!g_stream) return;
    sfx_handheld(NULL, 0);
    if (g_music) SDL_DestroyAudioStream(g_music);
    g_music=NULL;
    SDL_DestroyAudioStream(g_stream);
    g_stream = NULL;
    SDL_QuitSubSystem(SDL_INIT_AUDIO);
}

// Synthesized cues keep their quiet ceiling. The cartridge stream already
// contains the game's mix. Give it full scale at 5 and a gradual ramp.
void sfx_volume(int volume) {
    static const float gain[] = {0, .08f, .16f, .30f, .56f, 1.0f};
    int step = volume < 0 ? 0 : volume > 5 ? 5 : volume;
    g_gain = 0.018f * step;
    g_cartridge_gain = gain[step];
    if (!step) drop_handheld();
    if (g_handheld && !SDL_SetAudioStreamGain(g_handheld, g_cartridge_gain)) {
        drop_handheld();
        g_cartridge_failed = true;
    }
}

// a short tone: f0 → f1 glide, soft attack, exponential tail; wave 0 sine, 1 triangle, 2 noise-ish
static void tone(float f0, float f1, float dur, int wave, float amp) {
    if (!g_stream) return;
    int n = (int)(dur * RATE);
    if (n <= 0 || n > RATE) return;
    if (SDL_GetAudioStreamQueued(g_stream) > (int)(RATE * sizeof(float) / 4)) return;   // never pile up
    float *buf = malloc(sizeof(float) * (size_t)n);
    double ph = 0;
    uint32_t seed = 22222;
    float previous=0;
    for (int i = 0; i < n; i++) {
        float t = (float)i / RATE, k = (float)i / (float)n;
        float f = f0 + (f1 - f0) * k;
        ph += 2 * M_PI * f / RATE;
        float s;
        if (wave == 0) s = sinf((float)ph);
        else if (wave == 1) s = (float)(2.0 / M_PI * asin(sin(ph)));
        else { seed = seed * 1664525u + 1013904223u; s = ((seed >> 9) / (float)(1 << 23) - 1.0f) * 0.6f + 0.4f * sinf((float)ph); }
        float env = fminf(t / 0.004f, 1.0f) * expf(-k * (g_tour?2.9f:4.5f));
        float sample=s*env*amp;
        buf[i]=g_tour?.46f*tanhf(sample*g_gain*56)*fminf(1,(1-k)*24):sample*g_gain;
        if (g_tour) {
            previous+=.48f*(buf[i]-previous);
            buf[i]=previous;
        }
    }
    SDL_PutAudioStreamData(g_stream, buf, (int)(sizeof(float) * (size_t)n));
    free(buf);
}

// Effects share one queue, so the largest simultaneous mix is one cue plus music.
void sfx_play_game(int kind, bool survivors) {
    g_tour=survivors;
    if (g_gain<=0) return;
    if (kind>=SFX_STASH && kind<SFX_STASH+32) {
        // Latches, opening chord and reel hits climb a different scale per tier.
        static const float notes[4][8]={
            {196,247,294,392,784,0,0,0}, {220,330,440,554,660,880,0,0},
            {262,330,392,523,659,784,1047,0}, {294,440,587,740,880,1109,1319,1760}
        };
        int n=kind-SFX_STASH, beat=n%8;
        float hz=notes[n/8][beat];
        if (g_stream) SDL_ClearAudioStream(g_stream);
        if (hz>0) tone(hz*(beat<3?.74f:.95f),hz,beat<3?.12f:.32f,beat<3?2:1,.95f);
        return;
    }
    if (g_stream && (kind==SFX_DASH || kind==SFX_DAMAGE)) SDL_ClearAudioStream(g_stream);
    switch (kind) {
    case SFX_EAT: tone(660, 990, 0.07f, 0, 1.0f); break;
    case SFX_BONUS: tone(520, 1560, 0.22f, 1, 0.9f); break;
    case SFX_DIE: tone(220, 55, 0.45f, 2, 1.0f); break;
    case SFX_MOVE: tone(440, 440, 0.03f, 0, 0.4f); break;
    case SFX_SELECT: tone(880, 1320, 0.06f, 0, 0.6f); break;
    case SFX_BACK: tone(660, 440, 0.06f, 0, 0.5f); break;
    case SFX_POWER: tone(300, 1200, 0.35f, 1, 0.9f); break;
    case SFX_DASH: tone(190,1380,.16f,2,.85f); break;
    case SFX_DAMAGE: tone(165,45,.19f,1,.95f); break;
    case SFX_GEM: tone(1175,1568,.065f,0,.45f); break;
    case SFX_CAST: tone(360, 200, .075f, 0, .52f); break;
    case SFX_HIT: tone(520, 520, 0.035f, 1, 0.6f); break;
    case SFX_BREAK: tone(900, 300, 0.09f, 2, 0.7f); break;
    case SFX_FLIP: tone(400, 800, 0.18f, 0, 0.7f); break;
    case SFX_LEVEL: tone(523, 1046, 0.4f, 1, 0.8f); break;
    default: break;
    }
}

// Eight bars at 120 BPM. The Deck sets the key and shifts the answering phrase.
// Bass, plucked bells and percussion enter in layers as the waves build.
static void score_block(float *out, int count, unsigned first, int deck, int wave, int level) {
    static const int key[]={0,3,5,7,2,9,-2,4};
    static const int bass[]={0,-5,-2,-7,0,-5,3,-2};
    static const int melody[]={12,19,22,19,15,0,10,7,12,0,15,19,24,22,19,0};
    const unsigned beat=RATE/4;
    while (count>0) {
        int step=first/beat, offset=first%beat;
        int n=count<(int)beat-offset?count:(int)beat-offset;
        int note=melody[(step+((step/16)%2)*deck)%16];
        float root=110*exp2f((key[deck]+bass[step/8%8])/12.f);
        float bell=root*2*exp2f(note/12.f);
        for (int i=0;i<n;i++) {
            float t=(offset+i)/(float)RATE, phase=2*M_PI*t;
            float env=fminf(1,t*160)*fminf(1,(.25f-t)*64);
            float v=.26f*sinf(phase*root)*expf(-9*t);
            if (note && (wave>=2 || step%2==0))
                v+=.17f*(sinf(phase*bell)+.21f*sinf(phase*bell*2.01f))*expf(-16*t);
            if (step%4==0 || (wave>=3 && step%8==3))
                v+=.31f*sinf(phase*58+9*(1-expf(-44*t)))*expf(-20*t);
            if (wave>=3 && step%2)
                v+=.06f*sinf(phase*6143)*sinf(phase*3571)*expf(-68*t);
            if (wave>=4 && step%4==2)
                v+=.12f*sinf(phase*root*3)*expf(-12*t);
            // Leave at least 6 dB for the simultaneous effects stream.
            out[i]=.42f*tanhf(env*v*level*1.69f);
        }
        count-=n;
        first+=n;
        out+=n;
    }
}

// Separate playback stream for simultaneous effects. Keep less than 100 ms queued.
void sfx_music(int deck, int wave, int level) {
    static unsigned cursor;
    static int last=-1;
    if (!g_stream) { last=-1; return; }
    if (deck<0 || !level) {
        if (g_music && last!=-1) SDL_ClearAudioStream(g_music);
        last=-1;
        return;
    }
    if (!g_music) {
        SDL_AudioSpec spec={SDL_AUDIO_F32,1,RATE};
        g_music=SDL_OpenAudioDeviceStream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK,&spec,NULL,NULL);
        if (!g_music) return;
        if (!SDL_ResumeAudioStreamDevice(g_music)) {
            SDL_DestroyAudioStream(g_music);
            g_music=NULL;
            return;
        }
    }
    if (last!=deck) {
        SDL_ClearAudioStream(g_music);
        cursor=0;
        last=deck;
    }
    float block[960];
    int queued=SDL_GetAudioStreamQueued(g_music);
    for (int i=0;queued>=0 && queued<(int)sizeof(block)*5 && i<5;i++) {
        score_block(block,960,cursor,deck,wave,level);
        if (!SDL_PutAudioStreamData(g_music,block,sizeof block)) break;
        cursor=(cursor+960)%(RATE*16);
        queued+=sizeof block;
    }
}
