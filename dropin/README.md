# Drop In — the BrOS boot chain

Power button to desktop as one designed sequence, in the deck's colors, around one motif: **the ring**,
signed **BrOS** (the OS; HyprBro is its desktop layer).

```
(startup menu) ──► Plymouth splash ──► SDDM greeter ──► desktop entrance ──► desktop
neon scene:      it collapses, a      opens on the      opens on the same    the overlay is
bands + tabs,    comet draws the      splash's last     ring + BrOS; the     gone (0 cost)
the ring behind  ring, "BrOS"         frame; the ring   word fades in the
a smoked-glass   resolves inside,     rises to frame    first beat, the ring
card, the house  the splash act       the avatar        expands as an iris
font, Br◯S       plays, it settles                      and the desktop
nameplate        on the keyframe                        blooms through it
```

The **keyframe** every stage agrees on: the lit conic-rainbow ring at the center of the output, radius
0.10 × the short side, with its bloom at 35 %, on `palette.bg`, and inside it the word **BrOS** (white-hot
Inter Display Bold, cap height 0.035 × the short side, `brandart.keyframe_text`). Plymouth ends on it, the
greeter starts and ends on it, the entrance starts on it. Geometry and glow math live once in
`lib/ringart.py` (the entrance re-implements the same formulas in GLSL and draws the word from a PGM that
`hooks/deck` renders). The BrOS logo kit (wordmark, badge, bare ring; SVG, PNG, terminal art) is in
`brand/` (see `brand/README.md`).



## Boot chain copy

The name is **BrOS** (capital B, small r, capital O S) and it doubles as an address: it reads "bros". Where
the boot chain says something, it speaks to them: a short lowercase sentence, a comma, **BrOS**, a period.
Where a bare wordmark is stronger (the keyframe, the menu title, the entrance), it stays the wordmark.
Other components that hand over to or from these screens use these strings **word for word** (Peace Out's
send-off ends on the shutdown and reboot lines).

| where | exact text | source |
|---|---|---|
| shutdown splash, under the ring | `peace out, BrOS.` | `plymouth/gen_plymouth.py` `txt_shutdown` |
| reboot splash, under the ring | `see you in a minute, BrOS.` | `txt_reboot` |
| offline updates, under the progress ring | `installing updates. hang tight, BrOS.` | `txt_updates` |
| firmware update | `updating firmware. don't power off, BrOS.` | `txt_firmware` |
| disk unlock, title over the system's own prompt | `unlock it, BrOS.` | `txt_unlock` |
| greeter, wrong password (in the field) | `That password didn’t work. Try again.` | `greeter/gen_greeter.py` `error_text` |
| greeter, no answer from SDDM after 12 s | `Sign-in is taking too long. Starting over.` | `timeout_text` |
| greeter date line | `THURSDAY · NOVEMBER 26` (uppercase, tracked; middle dot is a design choice, not a locale rule) | `date_format` |
| greeter, caps lock on | `caps lock is on` | `Main.qml` |
| boot keyframe (inside the ring), greeter start, entrance start | `BrOS` (wordmark, no sentence) | `lib/brandart.py` `keyframe_text` |
| Limine menu title | `BrOS` (on the nameplate, its O ringed in the rainbow) | `dropin.limine.branding` |
| Limine wallpaper (style `minimal` only), bottom margin | `Br◯S` (wordmark, the O is the ring) | `limine/gen_limine.py` |

## If the sign-in screen doesn't open

The startup check waits for sign-in, tries once more after a confirmed failure and then offers
keyboard choices. Use the arrow keys and Enter or press a number. **Try again** asks for an ordinary
restart. The retry stays spent across that restart until sign-in works. **Choose another version of
BrOS** appears only for a recognized startup menu with another entry. It explains how to select that
entry yourself, and its restart brings the menu up for 30 seconds. BrOS leaves the default alone. **More** leads to text sign-in and help with the log.

Plymouth has already released the display at this point. Starting it again could compete with sign-in.
On an idle startup console, a short-lived renderer uses the installed Plymouth artwork and Linux
framebuffer without taking display ownership. If that fails or a frame takes more than 2.5 seconds,
the same keyboard menu runs in text. Escape on the first page opens the usual text login. If the
keyboard menu itself cannot start, the startup check can still open the text login directly.
A password request, an active text console, a login or uncertain evidence stops intervention.

On older installations a finished update can retain its authorization for Undo. A restart from
this screen requires that authorization to match a finished journal, a completed legacy handoff
and its recovery plan. Incomplete or unreadable records, busy update locks, a promotion, a package
operation or a scheduled shutdown keep the restart on hold.

Edit the wording in [lib/recovery.py](lib/recovery.py). [lib/signin_check.py](lib/signin_check.py)
owns the safety checks and restart decision. The renderer never decides whether to restart.

## The startup menu (Limine)

BrOS starts without showing it. `dropin.limine.timeout` is the setting (Toggles → Drop In → Startup menu, or
`bro skip the startup menu` / `bro show the startup menu for 4 seconds`):

| Value | In `limine.conf` | What happens |
|---|---|---|
| `system` (default) | `skip_menu: yes` | Straight into BrOS. A PC with another system listed shows the menu for the file's own `timeout` |
| `0` | `timeout: 4`, `skip_menu: always` | Straight into BrOS whatever is listed |
| `4`, `10`, … | `timeout: N` | The menu, for that long |
| `-1` | `timeout: no` | The menu, until a choice |

A `timeout` typed into `limine.conf` by hand (anything but 4, the installer's, or 5, the base system's) counts
as a choice and keeps the menu. `skip_menu` belongs to `bros-limine`. A loader without it ignores the line and
shows the menu for `timeout`.

**Escape** opens the menu from the moment the loader starts until Linux takes over. **After a start that
failed** the menu comes up by itself, says so, and starts BrOS once more after 10 seconds. After two in a row it
starts the last system that worked, once. If that start fails too, the menu waits 30 seconds for a choice.
The loader keeps the count in the firmware variable `BrOSStart`; `lib/signin_check.py` (`start_record`) creates
it, puts it back to 0 at sign-in, and after a desktop that stays a minute writes the newest restore point's number
beside it. The first update to a loader that counts creates it too, so that update's own first start is counted.
Last good start has the design and
Boot Lineup the loader's side.



**The drawn menu.** With `dropin.limine.style = "neon"` (default) BrOS's loader draws a dial, a dated list of
earlier versions and the signs after a failed start. `limine/limlook.py` makes their pictures, one file per
screen size, and the loader's side says when the text menu below
shows instead. `limine/limdial.py` lays the same pictures out for Studio. `dropin.limine.branding` other than
`BrOS` stands above the dial.

**The text menu** behind it is a composed scene. Limine paints its menu as a text grid
over the wallpaper; with `term_background` fully transparent the wallpaper is exactly what shows behind the
text, so the house chrome is drawn into the wallpaper **around** where the text will be:

* **Bands** like the lock screen's: a dark scanline field behind a white-hot edge line with an accent glow,
  stepping down into a chamfered tab that holds the help lines, and up into one that holds the selected
  entry's comment and the countdown.
* **A nameplate**: Limine's `interface_branding` text `BrOS` on a small chamfered plate, its O ringed in the
  house rainbow (the letter itself stays real text, so it reads the same with no wallpaper at all).
* **The card**: chamfered smoked glass with a rainbow edge, corner tabs and scanlines, covering the whole
  scroll window of the entry tree, so the collapsed menu and a long snapshot list both sit in it. Limine
  prints ↑↑↑ / ↓↓↓ on the card's top and bottom edge when the list scrolls; the card has notches there.
* **The ring** behind the card, passing behind both bands, and faint circuit traces in the dark at the sides.
* **The house font**: `limine/limfont.py` renders JetBrains Mono NL Bold (OFL) into a code page 437 8×16
  bitmap at install time, with hand-drawn tree lines, ► and arrows that join across cells.
* **Colors**: the menu text and tree in the deck's accent; the selected entry is Limine's reverse video, a bar
  in the accent with the letters cut out of it (the glass shows through); key names in `accent2`, the
  countdown digit white-hot, comments muted.

**Pixel-exact, not approximate.** `limine/limlayout.py` is a port of the arithmetic in Limine 12.11.1's
`menu.c` (branding, help lines, tree centering, the scroll window, comment and countdown rows) and Flanterm's
grid (cell size, margins, centering, how reverse video and the spacing column are drawn), including Limine
quirks such as entry names measured in UTF-8 bytes. `test/t_limine_menu.sh` boots the generated ESP in QEMU and
compares Limine's framebuffer with the model's rendering: 0 differing pixels at 1920×1080, 2560×1440 and
1366×768, and with 12 snapshots expanded. The scene is regenerated for the panel's resolution and the deck
(font scale 1 below ~900 px, 2 at 1080–1200, 3 at 1440–1600, 4 at 2160).

**When something is missing, nothing breaks.** A font that fails its hash (Secure Boot with an enrolled config,
a corrupted file) is skipped by Limine; its own font has the same 8×16 cell, so the scene still lines up
(tested). `graphics: no` or no framebuffer: Limine's text console, no scene, same menu. If the firmware cannot
give Limine the panel's resolution, it picks another; the scene is then centered and the text no longer
sits exactly in it (still readable on the dark).

**What Limine can't do** (so the scene doesn't pretend): nothing moves except the countdown (no animation);
the menu is a text grid in one 8-dot-wide 1-bit font at one size, in positions Limine chooses (centered); one
color per text run, no glow or anti-aliasing on the text itself (the glow under the nameplate is painted
into the wallpaper); the selection can only be reverse video, and since it moves, the wallpaper can't frame
it. Entry subtitles: an entry's `comment:` shows under the menu, but limine-entry-tool rebuilds every kernel
entry (and its comments) on each kernel update, so dropin doesn't add bro-voiced comments; that would mean
editing entries we don't own. (Limine 12 does support a mouse: the selection follows the pointer and a click
boots.)

`dropin.limine.style = "minimal"`: round 5's look (the big unlit ring, the stock font, a small wordmark in the
bottom margin).

## Pieces

| dir | what | runs as |
|---|---|---|
| `limine/` | `gen_limine.py`: wallpaper + house font + a managed block of **global** Limine options (wallpaper, font, colors, palette, branding, margins, `terse`, font scale, resolution); `limlayout.py` (Limine 12.11.1's menu layout + a Flanterm-exact text renderer), `limscene.py` (the neon scene), `limfont.py` (the CP437 bitmap font), `limlook.py` (the drawn menu's pictures), `limdial.py` (its dial, for Studio) | install-root |
| `plymouth/` | `gen_plymouth.py` + `hyprbro.script.in`: one script theme, procedural acts on ~250 small PNGs (~830 KB total) | install-root |
| `greeter/` | SDDM 0.21 / Qt 6 theme (`Main.qml`, `Glass.qml`, `HexButton.qml`, generated `Kit.qml`) + generator, `kit.py` (the greeter kit: validation, the fallback frame) | install-root |
| `entrance/` | `hyprbro-entrance`: C + EGL/GLES3 wlr-layer-shell overlay, one shot | user (Hyprland fragment) |
| `lib/` | deck/rig reading with defaults, ring renderer, `brandart.py` (BrOS wordmark/badge from glyph outlines), `limineconf.py` (safe limine.conf edits) | — |
| `brand/` | the BrOS logo kit: `gen_brand.py` (any deck's palette) and `house/` (SVG + PNG 16–1024 + ANSI, house palette) | — |
| `hooks/` | `install`, `deck`, `doctor`, `bail` (user); `install-root` (system) | — |
| `bin/bro-dropin` | `bro dropin status / apply / acts / shuffle / preview / entrance / brand` | user |
| `tools/plyshot` | runs a theme through the **installed** Plymouth engine headlessly (frame dumps, CPU) | tests; install-root builds it and tries every new splash with it |
| `tools/qemu` | boots a throwaway disk (OVMF + Limine + host kernel + test initramfs) in QEMU, screendumps | tests |
| `tools/nested` | nested-Hyprland runners for the greeter, the entrance and the fragment | tests |

## The splash acts

Golden Era starts with Torus. Hackerman starts with Terminal. Choose Shuffle to rotate among several acts.

One theme holds every act; `Math.Random()` (seeded per boot from `CLOCK_TAI` nanoseconds in plymouthd)
picks one from the rotation at plymouthd start. No per-boot initramfs rebuild, no re-selection at shutdown.
Acts share sprite assets and render text in Plymouth. The generator uses small single-face fonts for both
the deck UI and mono families because mkinitcpio copies these files into each initramfs.

| act | what you see | cost (1080p, 1 core of an i7-1165G7) |
|---|---|---|
| `orbit` | three comets on their own orbits, tails tinted by the ring segment they pass | ~28 % |
| `ripple` | sonar rings of rainbow dots shed outwards, the ring flashes with each | ~30 % |
| `spectrum` | the rainbow turns inside the tube, HUD tick rings counter-rotate | ~42 % |
| `torus` | three dotted strands braid around the ring (30 fps) | ~50 % |
| `warp` | rainbow streaks rush out through the ring: hyperspace (30 fps) | ~28 % |
| `verbose` (Terminal) | a cockpit around the ring: five acts of the start on the left, instruments on the right, a timeline below. Hackerman adds green phosphor, glow and scanlines. | see NOTES.md |
| `verbose-phosphor` (Phosphor) | one big tube with large type and a huge count of the parts that are ready | |
| `verbose-ledger` (Ledger) | every part on one time axis: when it began, how long it took | |

### The boot log

Every line and number is real. The log has two sources:

- **PID 1** tells Plymouth the name of each service, mount and swap as it gets ready. `plymouth/units.tsv` turns the usual
  ones into words and sorts them into five acts (hardware, disks, system, network, sign-in). Any other part shows its own
  name.
- **`plymouth/boot-metrics`** starts once the disk is there. It follows PID 1's journal for when each part began, how long
  it took, what is still starting and what failed. It also reads the processor, memory, disk reads, network links, graphics
  and PID 1's own count of jobs. It only reads, runs at idle priority, and ends with the splash. A reading it doesn't have
  is left out.

A part that fails keeps its line and says "didn't start" in red. The log never waits: it opens within 0.2 s of the ring,
types each line without holding up the next, and goes when the PC is ready. Questions (a disk password) close it, and it
opens again after the answer. It follows a display that changes size when the graphics driver takes over, and is centered
on each display when there are two.

The words are pictures drawn ahead of time (`plymouth/console.py`), so nothing looks for a font while the PC starts: each
word Plymouth draws itself starts four programs. A 4K log is drawn at 1600 lines and made larger as it's shown, which keeps
its pictures under 200 KB.

`bro boot preview verbose` runs the installed Plymouth offscreen with a recorded start (`tools/plyshot/boot-status.sh`) and
four readings of this PC. Studio's Boot page runs the same script.

Shared behavior includes LUKS and password prompts, display messages, offline update and firmware progress,
shutdown, reboot, and the greeter keyframe. The three log acts bring the console forward shortly after the
menu ring collapses.

Curated from the 80 adi1090x themes the user had (contact sheets viewed one by one): the strong, on-motif
ones were circle_alt, circle_flow, colorful_sliced, angular, polaroid, spin, rings_2, abstract_ring_alt and
glowing; brand/character ones (alienware, rog, darth_vader, optimus, ironman, deus_ex) and the weak loaders
were out. None ships: the acts are originals in our style, inspired by what made the good ones good
(concentric rainbow rings → ripple, dotted torus → torus, HUD rings → spectrum). The pack stays in
`~/Downloads/plymouth-themes` (GPL-3; provenance of the Android-port frames unclear).

Choose the rotation with `bro boot shuffle orbit,warp,ripple`, then `bro boot apply`. The default rotation
keeps Terminal under the existing `verbose` key. Phosphor and Ledger join the pool when explicitly
added, including when you run `bro boot shuffle all`. Select one with `bro boot set splash verbose-ledger`
or say `bro make the boot log ledger`.

## Handover between stages

* **Limine → splash**: the menu's scene holds while the kernel loads (`terse: yes`: no loading lines), then a
  short black gap while the kernel takes the display is unavoidable; the splash opens on the big unlit ring
  and collapses it into the boot ring as a comet lights it.
  `UseSimpledrm=1` in `plymouthd.conf` lets Plymouth draw on the firmware's screen; without it the splash waits for the
  graphics driver, which can be most of a start. An encrypted drive's password screen still waits for the driver.
* **splash → greeter** (`dropin.handover`):
  * `plain` (default): plymouth-quit runs as usual (on Intel graphics `recovery.py` first clears the old frame the kernel
    would show until sign-in draws, about 20 ms), the screen goes dark briefly, the greeter's first
    frame is the keyframe and holds 260 ms before the ring rises.
  * `finish` gives the boot ring 0.4 seconds to settle before the normal Plymouth quit. The old frame is
    cleared meanwhile.
    Choose **Finish the animation** in Studio or say `bro finish the boot animation`.
    Both options let Plymouth release the display before sign-in. A short dark gap is possible.
    Old `retain` choices now use Standard. Keeping the last frame could prevent sign-in from starting.
* **greeter → desktop**: on Enter the gems fuse and the dial sweeps, then the page fades and the ring returns to the keyframe before
  `sddm.login()`; the entrance overlay's first frame is the keyframe. With autologin (no greeter) the chain
  is splash → entrance directly.

## Sign-in after a restart

In **Toggles → Bouncer → Ask after restart**, choose **Sign in automatically** and **Keep**, or say
`bro sign me in automatically`. Approve the change as an administrator. Anyone starting the laptop can
enter your account once the disk is unlocked. Choose **Ask for password** or say
`bro ask for my password at login` to restore the default. Logging out still shows the greeter.

The installer and the signed Drop In root hook share `lib/bros_signin.py`. The hook installs it as
`/usr/lib/hyprbro/bros-signin`. It uses the approved caller's account for the installer's
`/etc/sddm.conf.d/90-bros-autologin.conf` and refuses to replace another account or local edits.
Undo removes only that account's original drop-in. Deck and theme updates leave it alone.
Lock screen preferences, disk encryption, sudo and administrator prompts are independent.

## Greeter look

The login screen is the lock screen's sibling ("Twin"). It shows the same scene, scanline bands, neon clock and
neon password field, taken from the **greeter kit** that Bouncer exports as you. `bro dropin apply` asks for it
before it asks for root. The interface (manifest, files, checks) is `bouncer/KIT.md`. `gen_greeter.py --kit`
validates and re-encodes it (`greeter/kit.py`; root never copies a user's bytes through, and files must belong to
you). Without Bouncer, or with no usable plate for the boot panel, `kit.py` draws the same frame from the deck:
its bundled public art with the bands and field over it, and the clock from the shipped Chakra Petch. The theme
has one code path either way. The greeter is pre-login, so it never shows a personal picture. The kit forces a
procedural scene, and the fallback reads only `longboard/decks/<name>/wallpaper.jpg`, never the deck's
`wallpaper` key.

* **The ring is the avatar frame.** It starts as the keyframe, shrinks to 0.85 and settles at the kit's `focus`,
  which is the monolith ring's center, so the avatar sits inside the scene's ring. The user's photo, or the initial
  for SDDM's stock face, sits inside it. Under it is a nameplate of smoked glass. With several users, ‹ › chevrons
  flank it, and Left/Right on the focused nameplate switch users.
* **The dial** is 60 ticks around the ring (Peace Out's dial). At rest the ticks are dim. While the page is awake a
  glint walks round. On Enter the accent sweeps the full circle, together with the gem fuse, and then the page
  returns to the keyframe. A miss turns it the deck's red, fading back over 1.5 s.
* **The field** is drawn by the plate. QML adds the placeholder (`let yourself in`, in the date line's tracked
  caps), the gems at Bouncer's gem geometry, a caret after the last gem, and a lit edge when the field has focus.
  The house tag above the field carries the wrong-password and no-answer lines; caps lock shows under it (copy:
  "Boot chain copy").
* **The shoulders** of the bottom band: the BrOS wordmark on the left, and Peace Out hex tiles for Sleep, Restart
  and Shut down on the right, with labels. On a narrow shoulder only the focused tile shows its label.
* **Sessions.** Every Hyprland session is BrOS. The one you used last is kept, else the uwsm-managed one. A
  parenthesized variant that only names the session manager is dropped. The chooser (a chip in the left shoulder,
  a glass menu above it) shows only when more than one real choice is left, for example BrOS and Plasma (Wayland).
  The word "uwsm" is never on screen.
* **Keyboard first.** Typing goes to the password from any control. Tab walks password → session → Sleep →
  Restart → Shut down → users. Enter or Space activates; Esc clears the field or closes the menu. The focused
  control's neon edge goes white-hot with a wide glow.
* **Life without a shader.** The ring's bloom breathes, the dial's glint walks and the caret breathes. All of it
  rests after a minute without input, and the page is complete as a still.
* **Sizes.** The kit has a plate per output size (the boot panel, every output Hyprland lists, and 1920×1080).
  QML picks the exact device-pixel match, else the nearest aspect, and maps every rectangle through the plate's
  cover fit, so HiDPI panels get Bouncer's scale-2 layout. Labels never go below 13 px.

Evidence: shots/greeter-r2/<deck>.webp (every deck: 1920×1080, 1366×768, 1280×800, 1024×600, HiDPI 2×, one
and two users, photo, caps lock, wrong password, no answer, the chooser, keyboard focus), shots/greeter-r2/
handover-strip.webp, round 1 directions in shots/greeter-r1/.

## Greeter password gems

Typing mirrors the lock screen (bouncer/src/gems.h constants): every keystroke takes the next rainbow
color and springs in a faceted hex gem (underdamped spring ω 30 rad/s, ζ 0.42, ~23 % overshoot), with a
white birth flash (τ 0.07 s) and a glow that decays from 1.07 to 0.22 over 0.3 s; Backspace shatters the
last gem into its six facets with an ember (0.38 s); Escape scatters the row (0.42 s); Enter fuses the row
into a sweep of light (0.30 s) while the form fades and the ring returns to the keyframe; a wrong password
shakes the capsule. Animation runs only while something moves (one `FrameAnimation`), so a waiting
greeter is idle.

## Desktop entrance

`hyprbro-entrance` is started by the fragment `~/.config/hypr/hyprbro/80-dropin.lua` as the first screen is added, before
the desktop draws anything (`hyprland.start` comes with the first frame). On a returning desktop it maps an opaque OVERLAY
layer on every output, covers it with the deck background (the compositor paints the wallpaper as soon as it has read it),
hides the pointer, shows a still of the keyframe while EGL starts, then the keyframe itself, waits until Hyprland lists ≥ `min_layers` foreign layer surfaces (wallpaper +
bar) or `ready_timeout` (4 s), plays the reveal, destroys its surfaces and exits. A watchdog `alarm()` ends
it no matter what after ready_timeout + duration + 3 s. Clicks and the pointer reach the desktop from the reveal's first
frame on; the keyboard is never touched. The fragment also sets `misc.background_color` to the deck background so the
frames before the overlay maps already match, and turns off the overlay's fade and the first screen's opening zoom.

On a fresh, healthy session with Welcome enabled, the ring sits below windows and Welcome. The deck
hook keeps the center of the keyframe as a still, so the first login can draw it without starting EGL.
The ring leaves as soon as the shell layers are up and Welcome has swapped a frame with its controls.
Welcome signals that swap in the current compositor's runtime directory. A loading card alone cannot
release the ring. Without the still it falls back to the animated entrance below windows. The same timeout
applies, and a missing or stalled compositor connection ends the wait early. Recovery sessions skip the
entrance. The greeter and the desktop have separate displays, so this covers only the desktop side.

| `dropin.entrance` | |
|---|---|
| `iris` (default) | the ring expands past the corners, the desktop appears inside it, bloom flash at the start |
| `crt-warmup` | the ring collapses into a dot (0.28 s), then **bouncer's unlock warm-up verbatim** (bouncer/src/shaders.h `FS_CRT_ON`: dot 0.16 s, line to 0.34 s, springy open with an overscan bounce, bloom + scanlines out by ~1.08 s), so boot and unlock warm up the same way |
| `none` | no overlay |

Cost (perf review, docs/perf/dropin.md): while the keyframe holds the surface declares itself opaque, so
Hyprland culls the desktop starting up underneath (measured 314–396 → 25–32 ms/s of Hyprland GPU); the hold
breathes at 30 fps and the reveal runs at the configured rate, paced by time as well as frame callbacks
(DisplayLink outputs answer callbacks at once); the buffer is the output's real pixel size via viewporter +
fractional-scale-v1 (1920×1080 on the 1.5× panel, not 2560×1440). The crt-warmup's scanlines are compiled
from bouncer's published `bouncer/shaders/scanlines.glsl` (3 logical px pitch at any scale).

Send levels: `full-send` as above; `chill` shortens it to 65 % at ≤ 30 fps; `locked-in` skips it. Bail:
the loader skips the fragment while bailed, `hooks/bail` kills a running overlay.

## Deck keys (all optional; defaults in `lib/dropin_common.py`)

```jsonc
"palette": { ... },               // rainbow stops, bg, surface, fg, muted, accent, accent2, warn, bad
"motif": "ring",                  // only "ring" is drawn so far
"fit": { "font_ui": "Inter 11", "font_mono": "JetBrains Mono 11" },
"dropin": {
  "plymouth": "torus",            // shuffle | off | orbit | ripple | spectrum | torus | warp | verbose | verbose-phosphor | verbose-ledger
  "rotation": ["orbit", "ripple", "spectrum", "torus", "warp", "verbose"],
  "entrance": "iris",             // iris | crt-warmup | none
  "entrance_wordmark": true,      // "BrOS" in the entrance's keyframe (the greeter ends on it)
  "entrance_duration": 1.6, "ready_timeout": 4.0, "min_layers": 2,
  "handover": "plain",            // plain | finish
  "limine": { "style": "neon",   // neon (the drawn menu) | minimal (round 5: unlit ring, stock font)
              "branding": "BrOS", "wordmark": true, "timeout": null, "resolution": null }
}
```
`~/.config/hyprbro/dropin.json` (written by `bro dropin shuffle`) overrides the deck's `dropin` keys.

## Commands

```sh
bro dropin status                 # one-line doctor + what is installed + pending
bro dropin apply --dry-run        # the full root plan (as you; reads what it can)
bro dropin apply                  # sudo: Limine + splash + greeter and transition
bro dropin apply --uninstall      # everything back as it was
bro boot preview verbose          # render Terminal through the real Plymouth engine
bro boot set splash verbose-phosphor # choose Phosphor and apply Plymouth
bro dropin entrance crt-warmup    # render the entrance offscreen
bro dropin brand [OUTDIR]         # the BrOS logo kit in the current deck's colors
```

## Studio's Boot page

Each setting on it is shown by the boot screens' own code, for the Deck in use. `lib/studio_stage.py` makes the parts the
way `bro boot apply` does and keeps them in `~/.cache/hyprbro/boot-stage`.

| stage | what it runs |
|---|---|
| `customize/SplashStage.qml` | the splash's own Plymouth script (`customize/splash.js` reads the language), with its own pictures |
| `customize/EntranceStage.qml` | the entrance's shader over your own desktop. After an edit of `entrance/hyprbro-entrance.c`, run `tools/entrance-shader.py` |
| `customize/SignInStage.qml` | the sign-in theme itself, with a stand-in for SDDM |
| `customize/MenuStage.qml` | the menu's picture and text from `limine/` |

## Tests (none needs root; none touches the live session)

```sh
python3 test/test_studio_stage.py                  # what Studio's Boot page draws with: the shader is current, menus, entrance, splash
python3 test/test_limineconf.py                    # byte-identical entries, exact restore, refusals, CRLF, non-UTF-8
test/t_boot_hash.sh                                # word-only source edits keep boot_hash; code/deck changes don't
test/t_entrance.sh                                 # self-test, keyframe, BrOS wordmark, scanline pitch (NESTED=1: 1.5x buffer)
test/t_keyframe_stages.sh                          # splash, entrance (NESTED=1: greeter) and Peace Out's send-off end vs the keyframe
tools/keyframe.py WxH OUT.png                      # the shared keyframe (ring + bloom + "BrOS") as a PNG, for any stage's test
test/t_entry_tool_keeps_block.sh                   # the REAL limine-entry-tool --add-kernel keeps our block (bwrap, scratch /boot)
test/t_root_sandbox.sh                             # install-root for real as uid 0 in a user namespace, scratch
                                                   #   copies of /boot /etc/plymouth themes sddm systemd; real
                                                   #   limine-mkinitcpio; install, reinstall (no-op), uninstall (byte-exact)
tools/plyshot/render.sh THEME OUT ACT MODE WxH S FPS [EVENTS]   # e.g. "2:password:Unlock:3" "4:quit"
test/t_limine_menu.sh                              # the neon menu in REAL Limine (QEMU) == limlayout's prediction, pixel for pixel,
                                                   #   at 3 sizes + 12 snapshots expanded; font-hash and text-mode fallbacks; editor
tools/qemu/boottest.sh WORK menu|menu-expanded|menu-editor|boot|luks   # OVMF + Limine + kernel + test initramfs, screendumps
tools/qemu/menu_match.py DUMP.png LIMINE_DIR       # a real Limine screen vs the model
tools/nested/greeter-test.sh THEME OUT "1 2 3"     # sddm-greeter-qt6 --test-mode in nested Hyprland
greeter/test/t_greeter_fixture.sh [OUT]            # offscreen Qt fixture (no SDDM/compositor/root): Bouncer's kit and the fallback,
                                                   #   refused kits (schema, symlink, owner), privacy, house copy, no "uwsm",
                                                   #   the session chooser rule, Tab through every control, keyframe, compact, HiDPI
greeter/test/shoot.py THEME OUT WxH SCENARIO [ICON]  # one fixture run (form typed error timeout caps hyprland multi focus handover;
                                                   #   FIXTURE_SCALE=2 for HiDPI); prints "fixture: fact" lines
tools/nested/fragment-test.sh FRAGMENT OUT         # the fragment launches the overlay, which exits by itself
entrance/build/hyprbro-entrance --selftest DIR --size 960x540 --mode iris
```
