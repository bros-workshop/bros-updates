# Living wallpapers

A living wallpaper is a Deck's own picture with a little life in it. It hears four things: a window opened here, a
window closed here, the pointer is there, and what the mouse effect has in the air. Everything else is Rain Check's: the same switch (`bro rain still`,
`auto`), the same pauses (covered, locked, screen off, lid closed, Chill, Bail, Less motion, a slow computer), the same
layer above the still and below the windows.

## Adding one

1. `rain/scenes/NAME.hpp`: a class made from `LivingScene` ([living.hpp](living.hpp)). Start from
   [scenes/probe.hpp](scenes/probe.hpp). Its pictures go in `rain/scenes/NAME/*.png`, 3 MB at most.
2. `rain/scenes.hpp`: its include, and one line in `livingKinds`. The number is buffer pixels per screen pixel: 1 for a
   picture with edges, .5 to .75 for soft light.
3. `rain/scenes.json`: `"NAME": ["DECK/wallpaper.jpg", ...]`, the pictures it moves in, panel 1 first.
4. The Deck: `"live": {"wallpaper": "NAME"}`. Beside its `deck.json`, `moving.jpg` and `moving.mp4` (960 x 540, a few
   seconds) show it moving in Studio, under Wallpaper, Motion.
5. On Christmas snow falls in its place for a day. `rain/skies.json` says what the picture does with it, under `snow`: water,
   a lantern, a ledge ([README.md](README.md)). Its fireworks on New Year's Eve have their places there too.

`tools/testguard run make -C rain test` runs every scene without a screen. It checks that the damage a scene reports adds
up to the right picture, and that the scene comes to rest.

## What a scene does

```cpp
struct Mine : LivingScene {
    Mine(int w, int h, const LivingLook &look);             // look.art: its folder. look.panel: 1, 2, 3. look.accent, look.fg
    double step(double dt, std::vector<Part> &parts);       // move on, list what shows, say when the next picture is due
    void paint(size_t part, Canvas &to);                    // draw part number `part`, inside its box
    void window(bool opened, double x, double y, double w, double h);
    bool watchesPointer() const { return true; }
    void pointer(double x, double y);
    void trail(const std::string &effect);                  // the mouse effect in use, such as "sparkles"; comes before pointer()
    bool watchesLights() const { return true; }
    void lights(const std::vector<AirLight> &);             // the mouse effect's lights now; empty when there are none
    bool sun(double &x, double &y, double &r) const;        // where the picture's sun is, if it has one
    void covered();                                         // windows are about to hide the picture
};
```

- **Everything is in buffer pixels.** `artX()`, `artY()` and `artScale` turn a spot on the 3840 x 2160 picture into one.
  A box may reach past the edges. `load(look.art + "/eye.png")` reads a PNG drawn for the 3840 x 2160 picture;
  `load(path, 2)` one drawn at half that size.
- **At rest a scene lists no parts.** The still picture is its resting pose, so starting, stopping and pausing never jump.
- **`Part.look` is what the part looks like now**, as a number. While its box and look stay the same, nothing is painted,
  sent to the compositor or drawn on the screen. Round it (`uint64_t(brightness * 64)`), and draw from the rounded value.
- **`step()` returns the seconds until the next picture**: 1/30 while something moves quickly, 1/10 for a slow sway, 4 for
  the next blink. `NOTHING_DUE` sleeps until something happens. `dt` can be long after a sleep.
- **Parts may overlap.** They are drawn in order. `Canvas` has `sprite()`, `light()` (adds light, never darkens) and
  `blend()`. For anything else use `to.pixels` inside `to.clip`.
- **`trail()` lets a picture notice its Deck's mouse effect.** The rabbit's hat glints where the Sparkles go by, and with
  any other effect it does nothing. Keep such an answer small and off to the side of the pointer: the effect is the show.
- **`covered()` leaves 1.4 seconds.** A window that opens over the whole picture is told first, then `covered`. A later
  `window()` or `pointer()` means the picture is in sight again.
- **`lights()` is for a reflection.** Fairy dust says where it glows (`fx_lights()` in
  [fx.h](../fluid/effects/fx.h)): up to 64 of `{x, y, glow, soft}`, `soft` being the radius of a haze and 0 for one bright
  grain. Moonshine answers in the wet floor, the cut glass and the water. Keep it to what the picture could really mirror,
  and draw it last: `lights()` says nothing about a still pointer, so it is empty again when the air is.
- **`sun()` is for a picture with one.** It returns the middle and radius in buffer pixels, and the Black hole mouse effect
  reads them and draws the light that runs between the two. Totality answers through `lights()`: a pulse when the hole
  stands in the sun, a sea that rises toward it, a tree that leans in. The hole is told also while it rests, so a scene holds its last bent picture until `lights()` is empty.
- When a window that hid the picture closes, the program starts again and hears `close` first thing.

## What it costs

The watcher (`watch.py`) already follows windows. It writes one line per event to the drawing program's standard input:
`screen LEFT TOP`, `open X Y W H`, `close X Y W H`, `covered`, in screen coordinates. The pointer is asked for 15 times a
second while it moves, less and less while someone only types, and never when nobody touches anything: the compositor
says when input stops and starts. A scene at rest wakes nothing. The lights are a small file in the session's own memory, written by the
mouse program only while it draws and read only while the pointer has moved lately.
