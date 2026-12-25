# Walk Through — `bro tutorial`

**Bruddy guides you through Linux 101** in a short film on your own desktop. Dolphin walks the folders it
talks about, a practice terminal types the commands it explains, and whenever it stops to explain something the
black bars slide in and the screen goes dark around the one thing it's talking about.


```
bro tutorial                     the whole thing, about twenty minutes (picks up where you stopped)
bro tutorial house               Show Me Around, three minutes  (bro show me around)
bro tutorial files               where everything is            (bro where is everything)
bro tutorial terminal            terminal commands              (bro explain linux terminal commands)
bro tutorial fixing              how we fix things              (bro how do we fix things)
bro tutorial again               from the top
bro tutorial --text [PART]       the same, as text in this terminal
bro tutorial stop | status       end one that's playing | what you've watched, where you stopped
bro tutorial set pace relaxed|normal|quick     bro tutorial set turns on|off     get | unset
bro tutorial set voice on|off    whether the guide talks in the house tour
bro tutorial check               every beat is safe to run and every command it teaches exists
```
Sentences: `bro show me around`, `bro where is everything`, `bro explain linux terminal commands` (or `explain terminal commands`),
`bro how do we fix things`, `bro teach me linux`, `bro show me the folders`, `bro what were those commands`,
`bro make the tutorial slower`, `bro skip my turns in the tutorial`, `bro stop the tutorial`. `bro what is /etc`
(or `/var`, `/proc`, `sudo`, `the pipe`, `PATH`…) answers in a card and points back here.

In the film: **Space** pauses, **→** next, **←** back, **Esc** stops (or the four buttons in the bottom bar). Started
from a terminal, the command finishes with the film and leaves the next part's sentence typed at your next prompt
(fish and zsh; bash puts it under the up arrow): Enter plays it.

## Show Me Around
An optional three-minute tour of BrOS itself, first in the list. You go to another workspace and back with Kickflip, try
on a Deck in Studio, find a headset that just turned up in Hardware and send the sound to it in Mixer, and learn that
Super is for BrOS and Alt is for apps. You press your own shortcuts; wait, and it does the step for you.

- **The workspace change is real**, and you finish on the workspace you started on, even if you leave half way.
- **Every panel is a practice copy.** While one is up, the tour holds your shortcuts, so Super+S lands in the practice
  Studio and the real one stays closed. Bail still works. If the shortcuts can't be held, it asks for Enter instead.
- **Bruddy says it out loud**, shorter than the captions. The Voice button or V stops him mid-word and the choice is
  remembered; it's the same one as `bro turn the tour voice off` and Toggles' Tutorial page. Pausing pauses him, and the
  tour waits for him to finish before it moves on by itself. With the sound muted it's the tour with captions only.
- It teaches the keys you have now. If yours don't follow the Super and Alt split, it skips that room.
- It stands apart from Linux 101: `bro tutorial` doesn't include it, and replaying it never moves your place there.

## The three parts
1. **Where is everything** (~5 min). The filesystem drawn as a town: `/` at the top and seven neighborhoods
   (yours, programs, settings, changing, starting up, live and not on disk, other drives), every top-level folder a
   home with its path, a nickname and a live fact from this machine. The camera flies to each home, then Dolphin
   goes there by typing the path into its own address bar, and selects the file it's talking about by typing its
   name. On the way: hidden dot folders, your BrOS settings, your Steam games, the `/bin` signpost opened in
   Dolphin's split view (it really is `/usr/bin`), what's inside hostname, os-release and fstab, the last lines of
   pacman.log, your battery's charge as a one-line file in `/sys` (live), and how many programs are running.
2. **Terminal commands** (~9 min), in a practice folder `~/bro-practice` made with a few files to play with and
   thrown away at the end: the shape of a command, moving around (pwd, cd, `..`, `~`, Tab, history), making things
   (mkdir, touch, `>`, `>>`, cp, mv, rm, `-r`, `-p`), reading (cat, head, tail, wc, less), finding (grep, find,
   wildcards, which), plumbing (`|`, `&&`, `||`, `;`, `2>`, `/dev/null`, `$( )`, quotes), variables (HOME, PATH,
   your shell vs the bash in online guides), running programs (Ctrl+C, copy and paste in a terminal, pgrep, `&`,
   jobs, kill, top), owners and admin (ls -l, chmod, `./`, sudo, pacman), help (`--help`, man) and the keys that
   save you. The **anatomy card** beside the terminal colors every part of the command by its role and says what it
   does; output that matters lights up inside the terminal.
3. **How we fix things** (~6 min): the commands to use when something goes wrong, run live on this machine, each with a badge:
   *reads only* (run), *changes things* or *needs your password* (typed, explained, wiped, never run). What am I
   running (os-release, uname, hyprctl version, pacman -Q), what hardware (lspci -k, nvidia-smi, glxinfo and
   prime-run, lsblk, df, free), what went wrong (systemctl --failed, a user service's status, journalctl for this
   boot and the last one, coredumpctl, pgrep), your terminal vs your desktop (PATH, `systemctl --user
   show-environment`, `/proc/…/environ`, `~/.config/uwsm/env` and appending settings with `>>`), the one-paste check
   (`bash <<'CHECK'`, run for real inside bash), sudo, and the bro commands that do these jobs for you.

Twice per part it hands you a turn ("open Downloads", "type ls"); it notices when you do it, and does it for you
after a few seconds if you don't. `bro tutorial set turns off` makes it do everything itself.

## Where it won't play
No desktop (a TTY, SSH), bailed, or a game running (Send locked in): it says so and gives you the text version
instead, by itself. Bail and a game starting end a film that's playing. An open Welcome tour steps aside first
(it resumes where it was). Welcome's last card offers the tutorial.

## How it's built

| piece | what |
|---|---|
| `data/files.toml`, `terminal.toml`, `fixing.toml` | the three parts: every beat's words, what Dolphin opens, what the terminal runs, what lights up ([format](data/FORMAT.md)) |
| `data/house.toml`, `lib/walkthrough/house.py`, `ui/House.qml` | Show Me Around: the script, the practice rooms' state, the practice rooms |
| `voice/`, `lib/walkthrough/voice.py`, `ui/Voice.qml` | what he says in it (`house.toml`) and the recordings, which one fits the moment, the player. `tools/voice.py` records them; [credits](LICENSES.md) |
| `data/map.toml` | the town: neighborhoods, homes, glyphs, live facts |
| `lib/walkthrough/` (Python, stdlib) | `chapters.py` (beats with this machine's facts filled in, beats that don't apply dropped, reading time), `facts.py`, `anatomy.py` (a small shell tokenizer), `safety.py` (what may run by itself), `hypr.py`, `dolphin.py`, `practice.py`, `director.py` (the clock, the apps, the keys), `text.py`, `state.py`, `cli.py` |
| `ui/` (Quickshell) | one overlay layer: `Letterbox`, `Spotlight` (a shader: a feathered hole around the subject, corner vignette), `TownMap` + `Glyph`, `Anatomy`, `Peek`, `TitleCard`, the controls; clicks pass through except on its own buttons |
| `customize/walkthrough.json` | the Tutorial page in Customize and Toggles: play any part, pace, your turns, the house tour's voice, previews cut from real runs (`tools/make-previews.py`) |
| `welcome.json` | Welcome's last card: "Show me around the house" and "New to Linux? Learn the ropes" |
| `lingo.toml` | the moves, the sentences, the three settings, `bro what` cards for every top-level folder and a few terminal ideas |
| `hypr/walkthrough.lua` | the fragment: no desktop animations for the overlay layer and the practice terminal |
| `hooks/` | install (launcher entry "BrOS Tutorial", the Customize page, the fragment), bail and send (end a playing film), doctor |

**The director** (`bro tutorial`, Python) is the parent: it starts the overlay (Quickshell, line JSON over a private
Unix socket), the tutorial's own Dolphin and practice terminal, plays the beats on its clock, and handles pause /
back / next / Esc at any moment. Acting is a generator of pauses it steps through while it keeps reading keys.

**Dolphin, driven.** Its own process (`--new-window`, D-Bus name `org.kde.dolphin-<pid>`), started floated at its
place. It moves the way a person would: Dolphin's "replace location" action, the path typed key by key into that
window (`send_shortcut`), Enter; a file is selected by typing its name (type-ahead). Hidden files and split view are
Dolphin's own actions over D-Bus. D-Bus `openDirectories` would open a tab per folder, so it's only the fallback
(keyboard layouts other than US: the typed path couldn't be trusted). It runs on a **guest profile** rebuilt each
time: Dolphin's own config files are copies (plus a tour layout: Places shown; Information and Terminal hidden,
because a fresh Dolphin's Terminal panel only says "Konsole is not installed"), your theme settings are linked. It
looks like your Dolphin and nothing it does is saved to yours.

**The practice terminal** is kitty with the HyprBro terminal's look and your login shell, started with its own
remote-control socket (`allow_remote_control socket-only`). Text arrives with `send-text`, keys with `send-key`,
kitty's shell integration says when a command finished, `create-marker` lights up output. The shell keeps no
history (fish `--private`; bash and zsh get no history file) and skips the welcome art. `~/bro-practice` is made
fresh and removed at the end; a folder of that name that isn't the tutorial's is never touched (it uses another).

**Safety** (`bro tutorial check`, run by the tests): a `run` must pass `safety.py` — read-only commands anywhere;
mkdir/touch/cp/mv/rm/chmod and `>` only with relative paths inside the practice folder; no sudo, no package
changes, `kill` only for its own background jobs. `show` lines are typed and wiped with Ctrl+U, never run. Nothing
asks for a password.

**Any screen, any scale.** Everything is laid out in the monitor's logical pixels, the overlay's own size (a 1920x1080
panel at 1.5 gives 1280x720). The letterbox bars are one fixed height worked out from the screen in both the
director and the overlay (`director.bar_height`), and the windows are placed around exactly those bars; subtitles
shrink to fit two lines inside them instead of the bar growing over a window. The town sizes itself from its
rectangle and drops the fact line, then the nickname, before cutting anything; it never zooms (a zoom crops).
Dolphin in a small window starts one icon size down. Checked in the test bed at 1920x1080 at scale 1, 1.25 and 1.5.

**No borrowed animations.** The overlay and the tutorial's windows appear without the desktop's pop-in and Drip's
open/close effects (`no_anim`: the fragment `96-walkthrough.lua`, the windows' start rules, and the overlay's layer
rule applied for the session when the fragment isn't installed yet).

**Cost:** nothing when it isn't playing (no service; the fragment only holds those two rules). While playing: one
overlay, Dolphin or kitty.

## Testing (never touches the live desktop)
```
walkthrough/test/run.sh             offline (~20 s): unit tests (anatomy, safety of every chapter, facts and dropped
                                    beats, layouts at five screen sizes, peeks, text version, settings), bro tutorial
                                    check, the no-desktop fallback, set/get/unset, lingo check + the sentences,
                                    bro where is everything, bro what is /etc, studio check, hooks install ->
                                    uninstall leaves HOME as it was, doctor, shellcheck
walkthrough/test/nested.sh [PART] [SPEED]   the real thing in a HIDDEN nested Hyprland (silent special workspace,
                                    headless 1920x1080 output, private D-Bus, sandbox HOME, stubs for pacman,
                                    systemctl, journalctl, coredumpctl, bootctl, sudo, bro); a shot at every
                                    explanation and a contact sheet; afterwards its windows, the overlay and the
                                    practice folder are gone, your Dolphin config untouched. WALK_KEYS=SECONDS
                                    sends Space, Space, →, →, Esc to the overlay. WALK_MODE / WALK_SCALE: the screen
                                    (e.g. 1920x1080 at 1.5, the owner's laptop panel); WALK_RECORD=FILE records it.
walkthrough/test/house.sh OUT       Show Me Around by real key presses on a private, software-drawn Sway (run it
                                    inside topshelf/test/sway-bed.sh): every turn, leaving half way, playing it
                                    again, going on to a saved place in Linux 101, less motion at laptop size, and
                                    his voice on a private sound server with no speakers: pause, off, next, back,
                                    leaving, a kill, muted
```
Design: [DESIGN.md](DESIGN.md).
