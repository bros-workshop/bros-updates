# Show Off — `bro show off`

**Flex the desktop. Touch nothing.** One command plays a one-minute demo reel of BrOS on the monitor you're looking
at, using the real effects. Any key ends it, and nothing you set changes.

![the reel](shots/01-reel-keyframes.webp)

```
bro show off                     the whole reel, about 75 s
bro show off --short             the 30-second cut (decks, effects, cube)
bro show off --only decks,cube   just those acts (decks drip cube zone lock)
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
| outro | "That's BrOS.", the windows burn out, the picture folds into a dot | Show Off |

A lower-third caption in Peace Out's chamfered neon glass names each part and the sentence that does it (`bro ride
the hellfire deck`, `bro spin the cube`, …), so the reel teaches the commands too. Faceted gems at the lower right show
where the show is. Glitch never plays (HOUSE-STYLE 9): no glitch effects, no opt-in decks.

**Less motion** (Welcome's Motion setting, `HYPRBRO_MOTION`, the installer's choice, or GTK's animations switch, read
in LongBoard's order): no cube, no Drip, no moving saver or tube animation. The windows just appear, decks crossfade,
the effects/savers/lock looks come as stills on a glass card (each held ≥ 2.6 s), and the open and end are plain
fades. **Send:** `chill` (battery) = Drip quality 0.5 at ≤ 30 fps and the lightest saver; `locked-in` (a game runs) =
the show won't start, and if one is on, Send's hook ends it. **Bailed** = the show won't start; `bro bail` ends one.

![less motion](shots/03-less-motion.webp)

## How it works (and why nothing you set changes)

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

## Testing

`showoff/test/run.sh` runs the unit tests, a headless full reel ended by a real key press, a less-motion short cut,
and the window path on a **host compositor of the test's own** (stage goes fullscreen + focused there; moving focus
to another window ends it in ~2 s). Every run gets a throwaway HOME with all four XDG dirs, a hashed `.config`
canary, and a check that nothing appears outside `~/.cache/hyprbro/showoff`. Compositor runs hold
`~/.cache/hyprbro/qemu/vm.lock`. One show with frames or a clip:
`python3 -I showoff/test/stage_run.py OUT [--motion less] [--short] [--only …] [--record] [--interrupt-at S]`.
