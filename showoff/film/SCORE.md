# Show Off · A minor, 120 BPM, A4 at 432 Hz

The live cut uses the Stab Pulse hook with the bent lead and the Whistle Hop bass.
The old demo played it in E minor. The new lead sits a fifth lower, with the
octaves of the bass chosen for each chord. The ending stays on E major. The
opening B is the fifth of that last chord and the ninth of the new home chord.

## Playing the edit

[The cue sheet](../media/score/cues.json) gives the eight routes, legal joins,
elastic points, hits and optional voice takes. Bar and beat numbers in it start
at one **inside the file**. Beat 4.5 is halfway through the last beat. Read
the matching spectrum from frame zero at 60 fps. For a hold, repeat both its
audio and its spectrum. Resume the interrupted file at the same sample and frame.

Advance by 96,000 stereo frames per bar after Opus pre-skip. Mix the remaining
frames over the next piece at unity gain. Gamer Girl, Hellfire and Hackerman
carry one second of decay. All other edits end at the bar line. The four seconds
of E major are inside the last two bars. Every cut to Business is tail-free.
At E1, split Studio after 192,000 frames and resume at local bar 3. At E2 use
that same hold after the whole Studio file.

At E6n, hold on Vaporwave for up to four bars if Night Market is late. If the
lock still isn't ready, append `_without_nightmarket` to the route name and
use the `without_nightmarket` entries for E7 and E7z. Otherwise play all four
bars of Night Market before holding on its rain and keys. E7z leads to Zalgo
only on opt-in routes. After Zalgo use its own hold before the E7 Business cut.
E8 goes straight to the outro if the roulette is skipped. Skip its voice too.

## Listening notes

| Default bars | Listen for |
| --- | --- |
| 1–4 · Cold open | A high ping and a low B share the tube. Count the last three ticks. The missing fourth leaves a vacuum before the wipe. |
| 5–20 · Studio, Golden Era | The bass starts behind a wall. The dials add alternating clicks and the pills add glass. The head and mouse previews trade instruments. One telephone chord gives away the mullet. Undo winds four gestures back. One high beam at 19 opens into alternating left and right glass. Hints of the hook ride the returning B under E7. Silence at 20.4. |
| 21–26 · Gamer Girl | A bent droplet meets a bell an octave above the hook. The snare waits for beat three. The wobble answers in the gaps. Stardust brings in four kicks to the bar at 23. |
| 27–32 · Hellfire | Double-tracked metal and double kick run into a half-time pilot light. At 31 one open power chord has the room to itself. |
| 33–38 · Hackerman | The terminal ticks lead into the hook’s response. Survivors doubles the chip beat over a moving bass. A falling spray of short notes scatters with the window. |
| 39–44 · Hyperborea | The response arrives in fog, with three bars free of drums. The glass breaks and the pulse enters together. Two swipes leave only the air above 6 kHz at 44.4. |
| 45–48 · Vaporwave | Four changes of mind. Synthetic vowel chops, a half-time spiral, a tape stop on the throw with a clean bell over it, then the double-time burn. |
| 49–52 · Night Market | **Subversion 15.** The lock makes Vaporwave sit still for four bars. Rain falls on the awnings, the clock ticks on 49.3 and neon swells at the cross street on 51.1. The late electric piano and vowels stay in half time. The tape that stopped on the throw starts up under the knob on 52.1, reaches speed at 52.3 and gives way to one bright key at 52.4. |
| Optional four · Zalgo | The field stutters, repeats, loses a beat and comes back late. The title reverses and the gate tears it away. The last two bars ask the question again. |
| 53–54 · Business | Hard cut to a mono telephone line. Vibes answer over straight bossa rhythm, with a rim tap for the terminal. Hard cut out. |
| 55–60 · Roulette | The hook travels through Am, F, C and G as Hackerman, Hellfire, Hyperborea and Vaporwave pass it along. Listen for the long electric piano note on the fourth wipe. On the opt-in route Zalgo steals an early return to Am. Both cuts thin out over Gamer Girl’s F and Golden Era’s G before the drop lands back on Am. |
| 61–66 · Golden Era | Two bars of the half-time Original Mix, Prism glass, typing, a roll. The nod gets two silent beats at 64.3. The tube closes on E major at 65 and never resolves. |

Night Market answers Vaporwave over Cmaj9 and G6/9. Am9 and Fmaj9 pose the
question again so either Business or Zalgo can answer on the downbeat.

The eight holds keep just a little of each rhythm. Listen for plucked B in
Studio, skipping droplets in Gamer Girl, palm mutes in Hellfire, triangle
blips in Hackerman, suspended glass in Hyperborea, late electric piano in
Vaporwave, rain under scattered keys in Night Market and a stuck crushed bell
in Zalgo. The room wraps inside each bar.
The music needs no voice recording. The optional takes use the hush at 20.4,
the last half beats at 26 and 38, the thread at 44.4 and the last roulette beat.

## Render

Everything is synthesized here. The player only needs the checked-in media.
Use an external scratch folder for the virtual environment and 24-bit WAVs.
The render used Python 3.14, NumPy 2.5.5, SciPy 1.18.1 and FFmpeg 9.1 with libopus.
From the repository root, with `VENV` and `OUT` set to absolute paths, run

```sh
OPENBLAS_NUM_THREADS=1 "$VENV/bin/python" -I showoff/film/score_live.py "$OUT"
tools/testguard run env OPENBLAS_NUM_THREADS=1 "$VENV/bin/python" -I showoff/film/score_live_check.py "$OUT/score"
```

The renderer accepts optional segment names after the output folder. Copy
only the contents of `OUT/score/` into `showoff/media/score/`, then run
`showoff/bin/showoff-assets manifest showoff/media`. The checker decodes the
files, sums their tails, measures the eight routes, verifies the stops and
thread, and inserts one through four repeats at every elastic point.
