# Show Off

Run `bro show off` for a two-minute tour of BrOS on the focused monitor.
Any key ends it. A click, scroll, pointer movement, switching away or `bro show stop` also ends the show.

| Command | What you get |
| --- | --- |
| `bro show off check` | Try the first eight seconds |
| `bro show off --plan` | See the planned acts without playing them. Add `--json` for data |
| `bro show off --short` | Quick cut of the classic reel |
| `bro show off --only decks,cube` | Pick individual classic acts |
| `bro show off --motion less` | Play the calm cut once |
| `bro show status` | Check whether a show is running |

## The film

A line of light opens into the BrOS wordmark. Bruddy shows you Super+S. Studio changes
Top Shelf, tries mouse effects and Little Bro heads, spins the cube, and undoes the changes.
Big Bro gets a typed request to show the Decks. Gamer Girl, Hellfire, Hackerman, Hyperborea,
Vaporwave and Business each get their own look and remix. Watch for Bruddy Survivors
beside the terminal and a live walk through Vaporwave’s Night Market. Little Bro heads back
to Golden Era for the last chord.

LongBoard's saved glitch consent adds Zalgo. The film reads that choice without changing it.
The usual cut runs 2 min 12 s, or 2 min 22 s with Zalgo. If a ride usually takes over
0.75 s, the film skips the rapid final rotation and runs 2 min or 2 min 8 s respectively.
A slow entrance can add up to four two-second bars at a time. If Night Market misses its
last entrance, the music skips its eight seconds.

Less motion, individual acts and the quick cut use the classic reel. It also covers missing
media or an unavailable mixer. The classic reel includes the Decks, Drip, Kickflip, the
screensaver, and the lock screen in a preview that never locks. Less motion replaces the bigger movements with stills and fades.

## How it plays

The presenter opens on a painted frame. Two nested Halfpipe desktops run inside the mixer.
They have private homes, buses and sockets, and draw 1920 pixels wide on a panel that has them. As each desktop starts, LongBoard rides every
Deck once in its private home and keeps the files. A ride during the film writes those files and
reloads Top Shelf on the hidden desktop while the other plays. Each Deck brings its own
Top Shelf layout. [The pointers](film/arrows.py) are drawn once for both desktops.
Studio is the real window, in a private copy with [a timed driver](ui/StudioDriver.inc).
It tries things on, keeps them and undoes them, while [a stand-in owner](film/owner.py)
answers yes and the director changes the desktop on the same beat. It sits on the right,
under the part of Top Shelf it changes, so the close-up shows both.
Little Bro sits on a real window edge in front of Top Shelf.
The game plays a seeded run. Big Bro shows two lines of text with the mic and assistant off.
Night Market uses Bouncer’s offscreen renderer to show a slide without locking the computer.
The close-up draws the desktop at twice the size and crops from the tray’s corner.

[The live timeline](film/timeline.py) schedules cuts and holds. The film waits up to 50 s
for the first desktop before opening. The second starts in the background after the tray
close-up, with seven seconds to paint and warm its effects before the first Deck change. A late entrance can keep the pointer moving, open and
close a terminal, or turn the cube. A missing desktop gets a moving wallpaper card.
The mixer writes frame events, and the director logs first paints, ride times and cue delays.

[The cue sheet](media/score/cues.json) and [listening notes](film/SCORE.md) describe
the 120 BPM score. A single playback stream mixes the Opus segments, their decays and
optional local voice takes. The picture follows sample position corrected for device latency.
To use your own recorded “bro”, put a 16-bit WAV at `~/.local/share/hyprbro/voice/bro.wav`.
`bro-big.wav` and `bro-dry.wav` in the same folder override the two takes. The film never records.

The media ships in the signed desktop tree. Run `showoff/bin/showoff-assets check` to
verify the [file list](assets.manifest). The film reuses the shader cache warmed at login.
Run the unit suite with `tools/testguard run python3 -IB showoff/test/test_unit.py`.
For a silent headless measurement use a fresh work directory and the film wrapper.

```sh
FILM_LOCK_WAIT=0 showoff/film/run.sh "$work" python3 -IB showoff/film/show.py \
    "$work/run" --plugin "$build/hypr-showoff-mixer.so" --score "$PWD/showoff/media"
```
