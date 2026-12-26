# Little Bro

Little Bro is the BrOS desk pet. Pair a House or Skater body with House fire, Aurora or Golden Era. This directory holds his character, rig, clips, and desktop component.

## On the desktop

Little Bro starts off. Turn him on in Studio or SUPER+X → Customize → Little Bro, in the optional Welcome tile, or with `bro turn Little Bro on`. Choose a nominal height from 48 to 96 logical pixels with the Height slider or say `bro make Little Bro bigger` or `bro make Little Bro smaller`. Heads have different silhouettes. On Hyperborea he wears a scarf, on Zalgo a hoodie and on Business a tie. Pick one for every Deck, or none, under Costume, or say `bro give Little Bro a scarf` or `bro take Little Bro's costume off`. His top hat goes with any costume and any head: switch it on under Costume, or say `bro give Little Bro a top hat`. On Abracadabro he comes with it, unless you have put it on him or taken it off yourself. While he wears it he does a magic trick now and then, or when you say `bro ask Little Bro to do a magic trick`. Costumes and the hat need 3D graphics. His longboard is a well-ridden drop-through, the same one with every head, costume and Deck. When he settles, he breathes and shifts his weight every few breaths. Every 8 to 20 seconds or so he looks around, stretches, or catches himself nodding off, even when the keyboard and mouse have gone quiet. With external power he also takes longer breaks, including playing hacky sack on an empty desktop. Every few minutes he gets up for a stretch or some yoga, sooner after a long sit, and now and then for push-ups. Say `bro ask Little Bro to stretch`, `bro ask Little Bro to do some yoga` or `bro ask Little Bro to do some push-ups` and he does it as soon as he is free. Turn off Idle moments to keep him still. Breathing pauses during games, power saving, display sleep and lock, with animations off, and on Decks using calm or reduced motion. Reduced motion keeps eye-only glances and sleep. Studio can lift him for a moment, put him away for this session, or let him return. His surface accepts no pointer or keyboard input.

In Studio, switch Little Bro on or off, pick his head, adjust Height and Build, choose how much he talks and set Wandering. Changes apply immediately. Undo returns the last changed control to its value when you opened the page. **Body, games & more** opens the other controls.

Try `bro set Little Bro talk to chatty`, `bro make Little Bro stoic` or `bro turn Little Bro speech off`. Quippy is the default. The preview shows a sample without spending a live speech opportunity. Desktop remarks use the local text bank and a click-through surface. Ordinary windows can stay open. On his monitor Little Bro prefers empty space and can borrow a window edge, away from the pointer and any reported text cursor. He waits ten seconds after keyboard input and stays quiet during a mouse hold, Do Not Disturb, lock, games, fullscreen, mirroring or sharing. Recording streams and recognized meeting and presentation apps also suppress speech. A muted web call without a recording stream or a sharing signal may be indistinguishable from ordinary browsing. The worker can offer a daypart greeting, react after an idle pose or acknowledge being picked up and set down. Stoic can acknowledge a release. A line can be skipped for lack of room, motion, timing or the pointer. Off clears live speech immediately.

The terrain build gives him clear floor and bar berths, window rims, and the inside edges of a fullscreen app. He stays with his support while it is available, including when another window opens or takes focus. He checks the route when he moves and again when his destination moves. He briefly folds into his head if he loses his perch and there is no physical route. He changes outputs after focus settles and checks the new output's scale and bounds. The Studio game choice defaults to Step aside. Stay visible uses quiet motion. An overlay in any fullscreen app can prevent direct scanout. Locked In, Bail, the saver, the screen lock, and output power still take precedence.

The Hyprland feed publishes output IDs, window IDs valid for the session, stacking, focused and fullscreen flags, and logical rectangles. Drip adds a burn cue for the affected ID. Send supplies game and power-saving flags. Little Bro may sample the pointer's current position for a seated glance. His only persistent data are the person's settings. Pose PNGs and geometry live in the private session runtime. The window-world candidate can also use short-lived local app, title and content-kind context through the Screen awareness switch. Keystrokes and click events stay outside the actor, and its Wayland surface takes no focus and accepts no clicks.

## Build and test

The native Wayland client uses a C compiler, Make, pkg-config, Wayland with `wayland-scanner`, and Cairo. Rendering and the offline tests use Python 3, Pycairo, NumPy, and Pillow.

From the repository root, set `BRUDDY_BUILD_DIR` and `BRUDDY_PREVIEW_DIR` to scratch paths, then run the commands you need.

```sh
make -C bruddy BUILD="${BRUDDY_BUILD_DIR:?Set a scratch build directory}"
make -C bruddy test
python3 -IB bruddy/tools/desktop-previews.py "${BRUDDY_PREVIEW_DIR:?Set a scratch preview directory}"
```

The tests cover placement, settings, deck heads, and the session lifecycle with a mock compositor and surface. The preview generator draws a synthetic desktop and renders Little Bro with the Golden Era deck. Animated tiles pair a still PNG with a WebP loop. The size choices, Off, and the still idle setting use static WebP previews.

## Source layout

| Path | Contents |
|---|---|
| `src/` | Desktop controller, Wayland surface, settings, and pose definitions |
| `rig/`, `heads/`, `clips/` | Drawing, deck head effects, skeleton, and animation data |
| `customize/`, `lingo.toml` | Desktop controls, previews, and command catalog |
| `test/`, `tools/` | Offline tests and render tools |

## Licenses

The original BrOS code is covered by the repository’s [MIT license](../LICENSE). Little Bro’s rig, renderer, heads, props, and animation data are original to BrOS. See [Little Bro’s material notices](LICENSES.md) and the repository’s [distribution notices](../THIRD-PARTY-NOTICES.md). The build uses Wayland protocol definitions from [Fluid](../fluid/LICENSES.md) and [Zone](../zone/LICENSES.md). Their copyright and license notices remain in the protocol XML files.
