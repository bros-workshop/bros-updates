# Show Off film: pre-rendered clips

The parts of `bro show off` that cannot run live safely (boot, lock screen, screen savers, arcade, power
menu) are played in the film as short pre-rendered clips. Each comes from its component's own offscreen
renderer, needs no compositor, and runs through `showoff/film/run.sh` (empty environment, throwaway HOME,
the shared test-bed lock held for one chunk at a time).

```sh
python3 -I showoff/film/clips/render.py OUT              # every clip
python3 -I showoff/film/clips/render.py OUT boot-torus   # one clip
python3 -I showoff/film/clips/render.py OUT --list
```

Output: `OUT/NAME.mp4` (1920x1080, 60 fps, h264 crf 14, yuv420p, no audio), `OUT/sheets/NAME.jpg` (12 frames
with frame and beat numbers, the key frame marked), `OUT/sheets/overview.jpg` (every clip at its key frame) and
`OUT/manifest.json`. `manifest.json` here is the copy from the last full render: renderer and arguments, deck,
frames, beats, key frame, sha256 and size of each mp4, and a one-line note per clip.

The film runs at 120 BPM: a beat is 30 frames. Every clip is a whole number of beats and its key event sits on
a beat boundary.

## Clips

| Clip | Deck | Source |
|---|---|---|
| boot-terminal | Hackerman | Drop In's Terminal act through plyshot; script frames played at 2x |
| boot-torus | Golden Era | Torus act at 3840x2160, center-cropped to 1080p (2x closer) |
| lock-prism-ignite | Vaporwave | Bouncer Prism, d20, the first 3 s in real time |
| lock-prism-cuts | Vaporwave | crystal, d20, d6 and d8 on the beat over one continuous beam |
| lock-nightmarket-walk | Vaporwave | Night Market with dolly and props at 2.5x real time |
| lock-nightmarket-decks | four decks | one continuous dolly, a deck per 2 beats |
| lock-zalgo-slider | Zalgo | the opt-in glitch slider over Prism (30 fps source, doubled) |
| saver-starfield | Golden Era | stars spiral onto the ring (`--duration 14`) |
| saver-burnout | Golden Era | ember-edged holes eat the desktop (`--duration 18`) |
| arcade-launcher | Golden Era | CRT warm-up, the four live cards |
| arcade-shatter, arcade-grind, arcade-night | Golden Era | autopilot at its busiest (fixed seeds and warm-ups) |
| peace-menu | Golden Era | arrival stills, the 60 fps dial sweep, send-off stills to the BrOS ring |

## What is exact and what is not

- Bouncer, Zone and Arcade clips are deterministic: fixed times, seeds and warm-ups.
- The power menu binary writes stills at fixed instants (7 for the arrival, 12 for the send-off) and a 60 fps
  dial sweep at 1280x720 only. The clip shows each still until the next one's time (stop-motion, no blending)
  and upscales the sweep. Smooth arrival and send-off need a `--times` option in `hyprbro-peace render`.
- Plymouth clips are captured on the wall clock. The theme script's clock advances one step per refresh, so
  `render.py` keeps one frame per refresh (exact duplicates dropped) and plays them at the script's rate. Boot
  events arrive on the wall clock, so the log's pace and the exact frames vary a little between runs; the key
  frame is found by measurement (console appearing, torus bloom) and moved onto its beat.
- `plycap.sh` is `dropin/tools/plyshot/render.sh`'s jail (bwrap: read-only root, no network, no `/dev/dri`) with
  two film-only changes: frames go through a FIFO into ffmpeg (8 MB raw frames stalled on disk writeback), and
  `fcmemo.so` is preloaded. Plymouth's label-freetype plugin `popen()`s `/usr/bin/fc-match` for every
  `Image.Text`, which held the Terminal act to a few refreshes a second; the shim runs each distinct fc-match
  command once and replays its answer, so the fonts are the same.
- The Terminal act's gauges are fed made-up `hyprbro:stat` packets (host "bros"); nothing comes from the
  machine that renders.
- `desktop-golden-era.jpg` is a frame of a sandboxed Golden Era take (sample windows only). It is the desktop
  the savers burn and fly away from.
