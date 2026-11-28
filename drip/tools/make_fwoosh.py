#!/usr/bin/env python3
"""Synthesize the hypr-burn close sound: a bassy FWOOSH as the flames take the window.

  python3 tools/make_fwoosh.py assets/fwoosh.wav [--seed N]

Layers (48 kHz stereo, ~2.3 s, numpy only):
  - whoosh: noise shaped frame-by-frame in the frequency domain, with a low-pass cutoff that sweeps
    up fast (ignition) and falls slowly (the blaze settles), pink tilt, decorrelated L/R
  - bass:   a falling sine "thump" (62 -> ~36 Hz) with soft saturation, plus a low roar of
    sub-120 Hz noise that swells with the fire
  - crackle: sparse short bright pops, denser early, thinning out as the window burns away
"""
import sys
import wave

import numpy as np

SR = 48000
DUR = 2.3


def stft_noise(rng, n, shape_fn, hop=256, win=1024):
    """Overlap-add random-phase noise whose magnitude spectrum per frame is shape_fn(freqs, t)."""
    window = np.hanning(win)
    freqs = np.fft.rfftfreq(win, 1.0 / SR)
    out = np.zeros(n + win)
    norm = np.zeros(n + win)
    for start in range(0, n, hop):
        t = (start + win / 2) / SR
        mag = shape_fn(freqs, t)
        phase = rng.uniform(0, 2 * np.pi, len(freqs))
        frame = np.fft.irfft(mag * np.exp(1j * phase), win) * window
        out[start:start + win] += frame
        norm[start:start + win] += window ** 2
    norm[norm < 1e-6] = 1.0
    return (out / norm)[:n]


def env_adsr(t, attack, peak_t, tau):
    a = np.clip(t / attack, 0, 1) ** 1.5
    d = np.where(t < peak_t, 1.0, np.exp(-(t - peak_t) / tau))
    return a * d


def main():
    out_path = sys.argv[1] if len(sys.argv) > 1 else "fwoosh.wav"
    seed = int(sys.argv[sys.argv.index("--seed") + 1]) if "--seed" in sys.argv else 7
    rng = np.random.default_rng(seed)
    n = int(SR * DUR)
    t = np.arange(n) / SR

    # ---- whoosh: cutoff 150 Hz -> 3.2 kHz by 0.2 s, then down to ~250 Hz by 2 s
    def fc(tt):
        if tt < 0.2:
            return 200 * (4500 / 200) ** (tt / 0.2)
        return 350 + (4500 - 350) * np.exp(-(tt - 0.2) / 0.55)

    def whoosh_shape(f, tt):
        c = fc(tt)
        lp = 1.0 / np.sqrt(1.0 + (f / c) ** 4)          # 2nd-order-ish low-pass
        hp = 1.0 / np.sqrt(1.0 + (140.0 / np.maximum(f, 1.0)) ** 4)  # the bass comes from thump/roar
        tilt = np.maximum(f, 20.0) ** -0.2                              # gentle tilt: an audible rush
        return lp * hp * tilt

    wl = stft_noise(rng, n, whoosh_shape)
    wr = stft_noise(rng, n, whoosh_shape)
    w_env = env_adsr(t, 0.07, 0.28, 0.6) * (1.0 - np.clip((t - 1.8) / 0.5, 0, 1))
    # turbulent flutter of the flames: slow random amplitude wobble
    flutter = 1.0 + 0.25 * np.interp(t, np.linspace(0, DUR, 40), rng.uniform(-1, 1, 40))
    wl *= w_env * flutter
    wr *= w_env * flutter

    # ---- bass thump: falling sine with soft clipping
    f_b = 36 + 26 * np.exp(-t / 0.35)
    phase = 2 * np.pi * np.cumsum(f_b) / SR
    # upper harmonics let small laptop speakers 'imply' the bass (missing-fundamental effect)
    thump = np.sin(phase) + 0.45 * np.sin(2 * phase + 0.3) + 0.25 * np.sin(3 * phase + 0.9) + 0.12 * np.sin(4 * phase + 1.7)
    thump *= env_adsr(t, 0.025, 0.06, 0.55)
    thump = np.tanh(1.8 * thump) / np.tanh(1.8)

    # ---- low roar: sub-120 Hz noise that swells with the blaze
    def roar_shape(f, tt):
        return 1.0 / np.sqrt(1.0 + (f / 110.0) ** 6) * (1.0 / np.sqrt(1.0 + (25.0 / np.maximum(f, 1.0)) ** 4))
    roar = stft_noise(rng, n, roar_shape)
    roar *= env_adsr(t, 0.12, 0.45, 0.7) * (1.0 - np.clip((t - 1.9) / 0.4, 0, 1))

    # ---- crackles: short bright pops, denser early
    cl = np.zeros(n)
    cr = np.zeros(n)
    k = 0
    while k < 70:
        tc = rng.uniform(0.12, 2.0)
        if rng.uniform() > np.exp(-(tc - 0.12) / 0.8):  # thin out over time
            continue
        k += 1
        length = int(SR * rng.uniform(0.002, 0.009))
        burst = rng.normal(0, 1, length) * np.exp(-np.arange(length) / (length / 4))
        burst = np.diff(burst, prepend=0.0)  # crude high-pass: brighter pop
        amp = rng.uniform(0.2, 1.0) * np.exp(-(tc - 0.12) / 1.2)
        pan = rng.uniform(0.15, 0.85)
        i0 = int(tc * SR)
        i1 = min(n, i0 + length)
        cl[i0:i1] += burst[: i1 - i0] * amp * (1 - pan)
        cr[i0:i1] += burst[: i1 - i0] * amp * pan

    def norm(x):  # loudness (RMS over the loud part) normalization, not peak: noise has a high crest factor
        active = x[: int(0.9 * SR)]
        return x / (np.sqrt(np.mean(active ** 2)) + 1e-9) * 0.25

    cmax = np.max(np.abs(np.concatenate([cl, cr]))) + 1e-9
    left = 1.6 * norm(wl) + 0.55 * thump + 0.3 * norm(roar) + 0.35 * cl / cmax
    right = 1.6 * norm(wr) + 0.55 * thump + 0.3 * norm(roar) + 0.35 * cr / cmax
    # gentle overall fade so nothing clicks at the end
    fade = 1.0 - np.clip((t - (DUR - 0.25)) / 0.25, 0, 1)
    stereo = np.stack([left * fade, right * fade], axis=1)
    stereo *= 0.89 / np.max(np.abs(stereo))  # -1 dBFS peak

    pcm = (stereo * 32767).astype("<i2")
    with wave.open(out_path, "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    print(f"wrote {out_path}: {DUR:.1f}s, peak -1 dBFS, seed {seed}")


if __name__ == "__main__":
    main()
