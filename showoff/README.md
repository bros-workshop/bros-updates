# Show Off — `bro show off`

**Flex the desktop.** One command plays a demo reel of BrOS on the monitor you're looking at, using the real
effects. Any key ends it.

![the reel](shots/01-reel-keyframes.webp)

```
bro show off                     the whole reel, about 85 s
bro show off --short             the quick cut (decks, effects, cube, Zalgo)
bro show off --only decks,cube   just those acts (decks drip cube zone lock zalgo)
bro show off --motion less       the calm cut for one show (--motion full: the opposite)
bro show off --plan [--json]     what this machine would show, without playing it
bro show stop                    end a show that's on        bro show status   is one on?
```
Sentences: `bro show off quick`, `bro flex my desktop`, `bro show me what you got`, `bro demo mode`,
`bro stop showing off`. Any other sentence that starts with "show" (`bro show me around`, `bro show off the plasma`)
still goes to Lingo: `bro-show` hands it over.

## The reel

| act | what you see | made by |
|---|---|---|
| open | a white-hot scanlined line warms up out of black into the BrOS wordmark (Bouncer's tube) | Show Off |
| decks | three sample windows drop in (stardust, liquid, portal), then the deck changes under them every ~4 s: borders, glass, glow, wallpaper, window colors, fire | LongBoard's own fragments, Drip |
| drip | a window burns out in the deck's fire, reopens through a portal; one scatters into stars; one burns in Spirit blue | Drip |
| cube | a window on faces 2 and 3, the cube turns 2 → 3 → 4 → 1, the windows come home | Kickflip |
| zone | the deck's saver fills the screen and spirals into the rainbow ring | Zone (`hyprbro-zone preview`) |
| lock | the lock screen for the deck on stage, in a preview that never locks | Bouncer (`bouncer preview`) |
| zalgo | Zalgo's cyan and magenta wallpaper and palette, glitch window effects, and a scrambled lock slider in preview | LongBoard, Drip, Bouncer |
| outro | "That's BrOS.", the windows burn out, the picture folds into a dot | Show Off |

A lower-third caption in Peace Out's chamfered neon glass names each part and the sentence that does it (`bro ride
the hellfire deck`, `bro spin the cube`, …), so the reel teaches the commands too. Faceted gems at the lower right show
where the show is. Zalgo previews the opt-in glitch deck on the stage only.

**Less motion** (Welcome's Motion setting, `HYPRBRO_MOTION`, the installer's choice, or GTK's animations switch, read
in LongBoard's order): no cube, no Drip, no moving saver or tube animation. The windows just appear, decks crossfade,
the effects/savers/lock looks come as stills on a glass card (each held ≥ 2.6 s), and the open and end are plain
fades. The Zalgo stop becomes a short skip note. **Send:** `chill` (battery) = Drip quality 0.5 at ≤ 30 fps and
the lightest saver; `locked-in` (a game runs) =
the show won't start, and if one is on, Send's hook ends it. **Bailed** = the show won't start; `bro bail` ends one.

![less motion](shots/03-less-motion.webp)

## How it works

The show runs on a **stage**: a Hyprland compositor of its own (`lib/showoff/stage.py`) with its HOME and XDG dirs in
`~/.cache/hyprbro/showoff/stage`. On your desktop it is one window, which your compositor is asked to put on the
focused workspace, fullscreen, focused. That is the only request the show makes of your session. Inside the stage:

- the **installed** `hypr-drip.so` and `hypr-kickflip.so` builds are loaded, after checking their `builds` line names
  the running Hyprland's commit (a mismatch drops that act to stills). A plugin crash ends the stage, never your
  session;
- every deck is LongBoard's own `hypr.fragment()` of the deck resolved **without your overrides**, `dofile`d into the
  stage, with the window band kept above the caption (`gaps_out`);
- the sample windows are real toplevels (Quickshell `FloatingWindow`). Their titles name their effects, and Drip's
  `per_app` rules on the stage (`title:^bro-showoff-<win>-<open>-<close>$`) pick them;
- Zone's and Bouncer's own preview binaries run with `--size` at the stage size, mapped at full size, then fullscreen.

`lib/showoff/reel.py` builds the whole show as one JSON plan of acts and timed cues; `ui/shell.qml` plays it with a
single one-shot timer to the next cue (no polling) and draws the backdrop, captions, gems, gallery and the CRT
curtain. `lib/showoff/director.py` supervises. It refuses to start when bailed, locked in or already showing
(start lock + run file). It ends the show on stage input (any key, click, scroll or a real pointer move after a
1.2 s grace), on focus loss (your compositor's event socket, no polling), on SIGINT/SIGTERM/`bro show stop`, on
`bro bail` or `locked-in`, or at a hard time limit. Whatever ends it, the stage and everything in it exit.

**Cost:** nothing when no show is on (no service, no fragment, no timer). During a show: one nested compositor plus
the effects it shows, for about a minute.

## Files

| path | what |
|---|---|
| `bin/bro-show` | the move; non-show sentences go to `lingo/bin/bro-say` |
| `lib/showoff/{cli,director,stage,reel,env}.py` | CLI (argparse, walked by `bro lingo check`), supervisor, stage compositor, reel planner, read-only session facts |
| `ui/` | the stage UI (Quickshell): `shell.qml` (engine + layers), `SampleWin`, `Caption`, `Crt`, `Gallery`, `Gems`, `Chamfer`, `Theme` |
| `hooks/bail`, `hooks/send`, `hooks/doctor` | end a running show on bail or locked-in; one status line |
| `lingo.toml` | catalog: commands, sentences, tips |
| `test/` | `run.sh` (everything), `test_unit.py`, `stage_run.py` (one headless show + evidence), `host_run.py` (window path) |

## The show's files: where they come from

The new show's clips, score and light-bar data are too big for git. `assets.manifest` names every file with its
size and sha256; `assets.release` pins ONE archive of exactly those files: its sha256, its size, and its URL, a
release asset on the public update host (`https://github.com/bros-workshop/bros-updates/releases/download/<tag>/showoff-assets-<first 12 of sha256>.tar`).
The tag there is the release the archive was first published with: a later release that does not change the show
keeps the line, and nobody downloads it again.

`hooks/install` (user level) puts the files in `~/.local/share/hyprbro/showoff/`, first from an archive at hand
(`HYPRBRO_SHOWOFF_ARCHIVE`, `showoff/showoff-assets.tar` on a stick checkout, `~/.local/share/hyprbro/showoff-assets.tar`),
else, last of all, by `showoff-assets fetch` (`lib/showoff/fetch.py`): https to github.com and GitHub's release-download
hosts only, no other redirect; a 90 s stall timeout and no total-time limit; a partial download resumes from
`~/.cache/hyprbro/showoff/download/`; the archive's size and sha256 are checked against the pin, then every file
against the manifest as it unpacks. It prints "Getting the show's clips (75 MB)…", and on any failure one line ("The
show's clips will arrive with the next update; the classic reel plays until then.") and the update goes on. The next
`bro update` tries again, and so does `bro show off` (in the background, while the classic reel plays). Why the last
try failed is in `~/.cache/hyprbro/showoff/download/last.txt`. Never with `HYPRBRO_NO_LIVE=1`, `HYPRBRO_DRY_RUN=1` or
`HYPRBRO_SHOWOFF_NO_FETCH=1`; the tests use a `file:` URL and a loopback stub server
(`HYPRBRO_SHOWOFF_FETCH_TEST_URL`, which accepts nothing else) and never the network.

**A release that changes the show's files:** rewrite the manifest and pack (`showoff-assets manifest DIR`, then
`showoff-assets pack DIR showoff-assets.tar`), name the archive `showoff-assets-<first 12 of its sha256>.tar`, write
its sha256, size and URL (with the new release's tag) into `assets.release`, commit both, and upload the archive
before the tag is pushed (docs/UPDATES.md, "Cut and test a release"). The one live today:

    6c666ba05cdb08aaccc9c0fb0cb9f24a26b650e841230815fc12403efedb185d  78602240 bytes (75 MB)
    https://github.com/bros-workshop/bros-updates/releases/download/v2026.12.0/showoff-assets-6c666ba05cdb.tar

## Testing

`showoff/test/run.sh` runs the unit tests, a headless full reel ended by a real key press, a less-motion short cut,
a headless Zalgo showcase with deck and opt-in state canaries,
and the window path on a **host compositor of the test's own** (stage goes fullscreen + focused there; moving focus
to another window ends it in ~2 s). Every run gets a throwaway HOME with all four XDG dirs, a hashed `.config`
canary, and a check that nothing appears outside `~/.cache/hyprbro/showoff`. Compositor runs hold
`~/.cache/hyprbro/qemu/vm.lock`. One show with frames or a clip:
`python3 -I showoff/test/stage_run.py OUT [--motion less] [--short] [--only …] [--record] [--interrupt-at S]`.

## Regenerating the score

The film's score is code (`film/score.py` and its `score_*.py` modules: composition, arrangement, sound) and needs
numpy and scipy, which the system does not ship. Make a virtual environment once, anywhere outside the repo:
`python3 -m venv VENV --system-site-packages && VENV/bin/pip install scipy`. Then
`nice -n 10 VENV/bin/python -I showoff/film/score.py OUTDIR --cue main --hook 5 [--events FILE]` writes
`score.wav`, `spectrum.json` and `form.json`; `film/score_check.py OUTDIR --shape main` checks it. Without scipy
the score prints one line saying so. The show and `showoff/test/run.sh` do not need scipy: they play the rendered
files.
The score has no voice: the places held open for one (a phrase end's hole, the bright thread before a drop) are
left for the live show to fill with the user's own recorded take at run time.
The score renders at A = 432 Hz with notes a few milliseconds off the grid ("by hands") and Hellfire in its metal
tone; `--a4 440`, `--straight` and `--hellfire wall` give the other versions. Sections that answer the one before
(Hyperborea, the hold music) enter on the tune's response; `film/score_check.py` fails a cue where they do not.

### Your own "bro" (room left for it)

The new show leaves room for a recording of you saying "bro". If `~/.local/share/hyprbro/voice/bro.wav` exists, the
show plays it at the voice cues in `film/shots.json` (`voice`: bar, beat, gain, take); optional `bro-dry.wav` (the word
plain: mono 48 kHz 16-bit WAV, the word 0.3 to 0.6 s long starting about 10 ms into the file, peak near -1 dBFS) and
`bro-big.wav` (the same word made big, about 3 s with its tail) beside it are used for the two kinds of cue. The show
only plays these files: no processing but gain, no recording, no copying. A missing, short, silent or unreadable file
is the normal case and nothing plays in its place.

### The live show's sound: what was measured, and how

The score plays through the session's own audio (`pw-play`, else `paplay`), started 50 ms before film time 0.
Measured 2026-12-03 in a sandbox: a private PipeWire (quantum 1024 at 48 kHz, no realtime priority, the machine at
full load) with a null sink, the sink recorded and compared with the score. From starting the player to its first
sound: 39 to 71 ms. With the 50 ms lead the score sat +9.5 and -12.5 ms from its place in two whole shows, and did
not drift between events. When the audio graph missed a cycle (twice in one 164 s run, under that load) the score
moved one quantum (21.3 ms) later each time and stayed there: `pw-play` does not catch up. The six voice cues were
heard within about 30 ms of their places at the gains in the beat sheet. The light bars' data rises 2 to 3 frames
after the score (its own smoothing), so the bars read 85 ms ahead (`ui/film.qml`, `film/bar/bar.py`). Not measured: a
real output device's latency (a null sink has none), and the bars on the glass against the sound. If the sound is
ever heard late on real hardware, look first at missed cycles (each costs 21 ms for the rest of the show), then at
the device's latency.
