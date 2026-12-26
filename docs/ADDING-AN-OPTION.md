# Adding a customization option

## Contract 2

For a migrated page such as [Arcade](../arcade/customize/arcade.json), declare each setting in the owner's page. The Drip example below describes a contract 1 page and keeps its existing Lingo card until migration.

1. Use `"contract": 2` and give the option a stable key, type, label, short help, default and preview. List choice values or supply a numeric minimum, maximum and step with `min`, `max` and `step`. Deck settings use the schema’s bounds and `x-scope`. Use `--all` on both writes and resets for personal choices. Preserve per-deck values.
2. Give the owner both `set` and `unset` argument lists. An option with its own setter needs its own unsetter. Others inherit the pair from `store`. For example, Arcade's volume uses `["bro","arcade","set","volume","{value}"]` and `["bro","arcade","unset","volume"]`. Use `{json}` when the owner expects JSON. Use `try` on the option or page for a temporary preview.
3. In `store.current`, list sources in order of precedence. Arcade reads `[["assignments","~/.config/hyprbro/arcade.conf","{name}"]]`. Each entry has a format, path and field. Formats are `json`, `toml`, `assignments`, `text` and `deck`. Use an empty path for the resolved deck. In sources, `{key}` keeps the whole key and `{name}` drops the page prefix. Without an explicit list, use `store.local` then `store.deck_key`. An option that a Deck can set on a page that keeps its own file brings its own list in `sources`, as Little Bro’s top hat does.
4. Keep commands and phrases in the owner's `lingo.toml`. Remove migrated `[[setting]]` cards. Use `say` with `area` and `name` for exceptional spoken names and `aliases` for synonyms. A `control` of `"none: <reason>"` keeps a missing control visible to the audit. Omit the reserved `surface` field.
5. Regenerate the settings index and rescue files with `python3 -B lingo/tools/compile-settings.py` and `python3 -B lingo/tools/compile-rescue.py`. Run Lingo and Studio checks under the test guard. Verify the owner's allowed values and defaults, then save and reset across both interfaces.

## Studio or Toggles

A setting has one place. If a rich preview could show it, it belongs in Studio. If not, it belongs in Toggles. The page
file says so, and nothing else keeps a list:

```json
{"id": "drip", "sections": [{"title": "Which windows", "window": "toggles", "options": []}]}
```

- `"window": "toggles"` goes on a whole page, a section or one option. Without it, the setting is in Studio. A page can
  have some in each window, and each window shows its own.
- `"borrow"` on a Toggles page takes settings from another page. They leave that page. The owner still reads and saves them.
- `"see": "page.key"` marks a second copy of a setting. Only the named one is shown. `"see": "@afterglow"` names a Toggles
  area that has no page file.
- `"own_editor": true` is for a Toggles page drawn by its own QML, as the clock is.
- The name on the Toggles card is the page's name in `studio/share/navigation.json`. `"toggles"` there is its subtitle: one
  or two words, in the style of "Send · Energy". `GROUPS` in `studio/system_controls.py` picks the card's heading.

`bro studio PAGE [KEY]`, `bro toggles PAGE [KEY]` and search in either window open the right window at the right setting, so
an old link keeps working when a setting moves. `bro studio check` reports a window, a `see` or a `borrow` that names
nothing.

## A setting that belongs to one choice

Every setting can be reached and found. The ones that matter to what is picked now are in front, and the rest wait in one
closed group at the end of the list. A setting that only does something under one choice says so in the page, on a whole
section or on one option:

```json
{"title": "Hellfire · Torch", "part": "Torch", "for": {"key": "effect", "value": "hellfire"}, "options": []}
```

- `for` names the deciding option's key and its `value`, or `values` for several. The option can be a choice, a toggle or a
  pool. It works in both contracts and in either kind of page.
- `part` is the short heading under the picked thing's name. Leave it out when the section's title already says it.
- A choice can carry `"mark"` (a name from `studio/ui/adaptive/Mark.qml`) and `"color"` (`#rrggbb`, readable on a dark page).
  Its tile, headings and waiting line then wear them. Give both or neither.
- `"others"` on the page names the closed group. The default is "Not in use now".
- `"borrow"` on the page shows another page's settings among these. The other page still owns and saves them.

- `"with"` on a section or an option names the choice whose symbol and color it wears, when that choice has a page row of its
  own (Border width wears the picked Borders style).
- `"pinned"` on the page lists the choices that stay at the top as one short row each, in order.
- `"unmatched"` is the word for a choice when none of its tiles is what the desktop has now ("Yours"). A look the
  Deck came with reads "This Deck's".
- `"listed": false` with `"opens": "KEY"` gives a setting no line of its own, because it is part of that other one: Yours and
  the BrOS collection are shelves of Picture. Search still finds it and opens the other. `"shelf"` names the shelf to go to.
  `"listed": "in use"` has a line only while its `for` counts.
- `"more": "KEY"` names a button of the page that leads to more choices than the tiles show. It stands beside the tiles ("All
  installed…").
- A choice with `"family"` is a font, and its tile is its name in that font.
- `"each": "panels"` makes a list's value read "3 panels".
- `"short_label"` is the label on a narrow row. `"show": "%"` writes a slider's 0.17 as 17%.

Never use `visible_when`, and never leave a setting out because something else is picked. `bro studio check` reports both
as **Out of reach**, along with a `for` whose option or value does not exist and a color that is hard to read.

## Trying a page on

When the real thing can show a change before it is saved, the page declares its owner's helper:

```json
"try_on": ["python3", "-I", "{root}/fluid/lib/mouse.py", "wear"],
"mirror": true
```

Studio then plays every change live and offers **Keep** and **Put back**. The [protocol](../studio/README.md#trying-on) is
six words long. The owner must hold the trial in memory, for as long as the helper's connection is open and no longer, so
that a crash ends it too. `mirror` opens the big picture to the desktop behind it while the pointer is over it.
`"mirror": "worn"` also opens it while something is being tried and no other choice is under the pointer (Wallpaper).
`"try_on": false` on an option leaves that one to its ordinary Save.

### A stage with real windows

`"stage": {"samples": 1, "lines": [KEYS]}` puts real windows beside the choices. Leave `samples` out for two. `lines` are the settings written on
them, and `"stage": {}` writes the pinned ones.
A section or an option then says what the stage does when one of its settings changes:

- `"plays"`: `open`, `close`, `swoop` (a sample is carried aside and back) or `turn` (the desktop turns). Leave it out when the
  change shows by itself. A page can say it for all its sections.
- `"behind"`: a picture for behind the glass, when the wallpaper is too calm to show it.

The page's helper has to answer `stage` and `play` ([Studio's README](../studio/README.md#the-stage)).

### Tiles that move

`"preview": {"image": "....jpg", "reel": "...-reel.jpg", "fps": 12, "rest": 4}` on a choice plays a recording of the real effect.
A reel is one JPG with its frames stacked, 300 × 86 each, recorded from the real renderer. `rest` is the frame a still tile
shows, counted from 0. Pick the one that tells it apart from the others. Every new reel is part of the next update, so keep it
under 100 KB where you can.

### Colors

A text setting whose placeholder or `format` is a color gets a color picker on its page, and the desktop wears each color while
it is picked. `min_items` and `max_items` limit a list, `"color_alpha": false` leaves out transparency, and `"blank"` is the
label for leaving the list empty ("Deck colors"). When the list's places have names, `"color_names": ["Black", ...]` puts them
on the swatches, and a place left alone shows the Deck's own color. On a page without a live desktop, the setting's own stage
(below) wears each color while it is picked.

A page without a live trial says **Save**. Only something a person is trying on can be kept.

## A stage of your own

`"preview": {"stage": "part/customize/File.qml"}` on an option puts a QML file of the part's own in the big
picture. It gets `studio`, `option`, `candidate` (the choice under the pointer, or the one in use) and `resting`. It can also
offer:

- `face`, a `Component` that draws each tile. It gets `key` and `value`. `tileShape` is the tiles' height over their width.
- `under`, something of its own below the picture in a whole screen, in place of the page's other settings.
- `instead`, something in place of the tiles. Both get `host`, whose `select(KEY)` opens another setting of the page.

`"layout": "shelves"` shows the choices as pictures on shelves, one for each `group`. `BackgroundStage.qml` in
`longboard/customize` uses all of these.

## A page of things to do

When a page is mostly buttons, `action_page` shows what is true now beside one card per action:

```json
"action_page": {
  "sign": "gauge", "side": "#ffd166", "title": "What the effects cost", "detail": "Lift measures the power they use.",
  "state": ["bro", "lift", "last", "--json"], "cards": ["start", "deep", "resume", "report"]
}
```

`sign` is one of the neon signs in `studio/ui/adaptive/Prism.qml`. `cards` lists actions on the page, each with a `mark` from
`Mark.qml` and a `button`. The page's other settings follow as rows. `title` and `detail` show until the owner answers, so they
must be true whatever the answer is.

`state` is a command of the owner's that only reads. Leave it out when the page's own `get` answers. Either one adds `page` to its reply:

| Field | Meaning |
|---|---|
| `title`, `detail` | What is true now, in a person's words |
| `warn` | `true` when it needs a look |
| `lamps` | Which parts of the sign are lit, 0 to 1 each |
| `hide` | Actions that make no sense now |
| `off` | Actions to switch off, each with its reason |
| `until` | When to ask again, in seconds since 1970 |

A page that needs more than that can have a build of its own: a file in `studio/ui` that starts from `OwnPage.qml`, named in
`StudioEditor.qml`, and `"own_page": {"build": "energy", "color": "#b6f37d", "side": "#5ee4ef"}` on the page. `OwnPage.qml`
reads the settings, saves, undoes and shows what a search named. `SettingRows.qml` draws every setting the build doesn't show in
its own way, so nothing is lost when a page gains a setting. A choice of two shows there as a switch when the option names them, on
first: `"switch": ["higher", "signal"]`. The owner's `page` reply reaches the build whole, `state` works as
above, and `try_on` works as on any other page. Energy (`EnergyPage.qml`) is the example. A page about something that changes
by itself can name a program in `own_page.reads` that writes a line per change and ends with the page: Wi-Fi roaming
(`RoamPage.qml`, `roam/page.py`).

## Showing the real thing in the page

A program that can draw its own preview in a window belongs in the page. The page names the command:

```json
"guest": ["bro", "lock", "preview", "--follow"]
```

- The command opens one window and reads `{"show": KEY, "value": VALUE}` lines ([the protocol](../studio/README.md#the-real-thing-in-the-page)). It shows that option at that value, with the code that draws the real thing, and never saves. It ends when its input does. Programs in C can use `zone/src/common/follow.c`.
- `"guest": false` on an option or a choice leaves that one to its picture.
- An action on such a page (Passwords' At home) shows the program too, with the action's `button` beside it. The program hears an empty value.
- `"look": [x, y, zoom]` on an option moves close to what it changes: the center as parts of the window, then how much closer.
- `"guest_app": true` on the page is for an app window: it fills the picture at the desktop's own scale. Without it the program is a whole screen, drawn at the page's exact pixels.
- `"guest_glass": true` on the page is for a see-through window that is only looked at (Terminal): the wallpaper behind it is soft, as the desktop's blur makes it, and clicks and keys stay with the page.

A setting whose result is not a whole program can bring its own drawing instead:
`"preview": {"stage": "COMPONENT/customize/NAME.qml"}`. Studio gives it `studio`, `option`, `candidate` (the choice under
the pointer, or the number under the slider) and `resting`, and shows it once its `ready` is true. Hold still when
`resting` is true, when `studio.calm` is, and when the window is not in use. LongBoard's `WallpaperStage.qml` plays the
shell's own wallpaper shader on the person's own pictures this way; `longboard/tools/wallpaper-shader.py` keeps it the same.
The Boot page's stages run the boot screens' own code: the splash's script, the entrance's shader, the sign-in theme.

A stage can also have any of these:

- `live`: `{command, say, on, place, guest_glass, fills}` gives one part of the picture, or all of it, to a program (`zone/customize/EveningStage.qml`, LongBoard's `DeckStage.qml`). `fills: true` gives the program the shape of its `place` and not the screen's, for a window on a drawn desktop (`arcade/customize/ArcadeStage.qml`). On a page with a `guest` such an option also says `"guest": false`, or two programs start.
- `stands`: the colors that stand in for the ones a list leaves out.
- `bands`: `{CHOICE: [four colors]}`, drawn on the choice's tile.

To show something on a desktop, LongBoard's `Desktop.qml` draws the person's own picture with the real bar in their colors.

Choices on tiles ship a picture. A setting without tiles that has its own stage needs none.
A choice's `preview.tile` is the picture on its tile when the big picture is something else.

## Contract 1

An option saved in another file than its page's `store.local` names that file in its own `local` (Wallpaper crossfade, on LongBoard's Wallpapers page). When what a choice costs matters, `"explain": true` writes the shown choice's `help` under the tiles. On a one-page layout every tile carries its own (Low HP's Breathing). When a choice lets other people in, `"warns": true` shows the option's `notice` with a shield, in the color of a warning (Passwords' Lock screen).

This example walks through Drip's `drip.fire`, the color of the close effect.
The stored value is a named color such as `spirit`. Drip reads it when drawing
the fire, and both Customize and Welcome pick from the same choices.

## 1. Give the owner the setter and reader

In [Drip's settings module](../drip/settings.py), validate the string against
the known fire colors before persisting it. The deck schema also constrains
`drip.fire`. The main CLI entry points are `bro fx set fire COLOR` and
`bro fx get fire`. Test reading the saved value and rejecting invalid input
inside a throwaway home.

```bash
option_home=$(mktemp -d)
env -i HOME="$option_home" PATH="$PATH" HYPRBRO_NO_LIVE=1 bash -eu <<'SH'
bin/bro deck ride golden-era --no-hooks
bin/bro fx set fire spirit
bin/bro fx get fire
if bin/bro fx set fire typo; then exit 1; fi
bin/bro fx get fire   # still spirit
SH
rm -rf "$option_home"
```

## 2. Document the key and a sentence

Add a setting card to [the owner catalog](../drip/lingo.toml) and declare the
setter arguments on the existing `fx set` card. The existing `{fire}` Lingo
slot supplies the component's color names. The sentence can target the native
setter as shown below.

```toml
[[setting]]
key = "drip.fire"
summary = "the flame color when a window closes"
command = "fx set fire"
values = "@drip-fire"
first_run = true

[[phrase]]
say = ["make the closing fire {fire}"]
run = "fx set fire {fire}"
```

Run `bro lingo check`, `bro help fx set`, and `bro what drip.fire`. Confirm the
sentence resolves to `fx set fire spirit` before exercising it in the test home.

## 3. Render the preview and add the choice

Render the same closing effect the owner draws. From the checkout root:

```bash
render_dir=$(mktemp -d)
DRIP_OUT_DIR="$render_dir" drip/harness/render.sh \
  --effect burn --fire spirit --progress 0.4 --name fire-spirit
magick "$render_dir/fire-spirit/single.png" -resize 384x216 \
  drip/customize/previews/fire-spirit.jpg
rm -rf "$render_dir"
```

In [Drip's page](../drip/customize/drip.json) the `fire` choice inherits
`store.set = ["bro", "drip", "set", "{key}", "{json}"]` and
`store.deck_key = "drip"`. Add a tile with the output from the harness:

```json
{
  "value": "spirit",
  "label": "Spirit",
  "preview": {"image": "{root}/drip/customize/previews/fire-spirit.jpg"}
}
```

Ship the media for each choice alongside the page. Use
`"preview": "none: <reason>"` for an individual choice or a whole option
without meaningful visual output. Keep the reason specific. A Try action can supplement the media. Tag deliberate glitch
choices with `"opt_in": true` and set the BrOS-pick star when applicable.

## 4. Reference it from Welcome

In [the Effects chapter](../welcome/data/chapters.json), the fire option has
`"source": {"page": "drip", "key": "fire"}`. For new owner contributions put
the chapter or extension in `<component>/welcome.json`. Keep the options on a
Welcome route and reuse the Customize choices through `source`. Run
`bro welcome check`. When replacing a page key, register the old
`page.key` and its replacement in `studio/options.toml` and update all sources
and fallback pages.

## 5. Capture the nested check

From the root, start Top Shelf's isolated bed. Copy the owner page into
the bed's data directory and ask its scroll test to capture TS-1 at
1280×720 logical (1920×1080 at 1.5).

```bash
topshelf/test/testbed.sh start
bed_home=${TS_SANDBOX:-"$HOME/.cache/hyprbro/tmp/topshelf/home"}
bed_pages="$bed_home/.local/share/hyprbro/customize"
mkdir -p "$bed_pages"
sed "s|{root}|$PWD|g" drip/customize/drip.json > "$bed_pages/drip.json"
topshelf/test/scroll-test.sh --pages drip --outputs TS-1 --tag drip-fire
topshelf/test/testbed.sh log 100
topshelf/test/testbed.sh stop
```

Open the `drip-fire-TS-1-drip-*-top.png` and `*-end.png` screenshots in
`${SHOTS:-$HOME/.cache/hyprbro/tmp/topshelf/out/shots}` to check that the Fire color row and its preview appear and can be reached
by scrolling.

Run `bro studio check` and include the Lingo, nested Customize, and Welcome
results in the component report. The coverage command exits 0 with full
coverage, 1 with gaps, and 2 for invalid input. Use `--json` to filter
findings by the option in an otherwise incomplete checkout.

A component may list exceptions in its own `customize-exemptions.toml`.
Each `[[exemption]]` specifies an exact `key`, `surface` and nonempty `reason`.
Prefer the option's `preview = "none: <reason>"` for intentional preview gaps.

## Numeric options in Studio

Declare a `slider` or `number` with `min`, `max`, `step`, and an optional
`unit`. Studio draws a live schematic from the slider's candidate while
the user drags. Set `preview.schematic` when the setting's key and unit
give too little context for Studio to pick an illustration.

```json
{
  "key": "lean",
  "type": "slider",
  "label": "Lean",
  "min": 0,
  "max": 50,
  "step": 2,
  "unit": "°",
  "preview": {
    "image": "{root}/fit/customize/previews/cursor-lean.webp",
    "schematic": "angle"
  }
}
```

When 0 means something else, `"zero": "Never"` says so. A range too wide for one even slider lists its useful values in
`"stops": [60, 300, 900, 3600, 0]`, one notch each, with the default among them. Seconds read as minutes and hours by
themselves.

A `multi` setting that holds nothing until somebody chooses can say what is in use meanwhile, so its tiles show it:
`"inherited_choices": [...]` on the option, or `"inherited_choices_key"` with the name the page's `get` command reports it under.

When an owner can cheaply render the real appearance offscreen, add
`preview.argv`. The Fit renderer accepts
`["bro", "fit", "preview", "{key}", "{value}", "--output", "{output}"]`.
Each owner implements the interface used by its page.
The command receives the candidate, renders a small PNG to `{output}`,
and exits. It must avoid setters, live reloads, and opening windows. Keep
rendering below 150 ms where possible. Studio waits for 60 ms of settled
input, runs the command asynchronously, and caches the resulting image.
The schematic stays available while a render is running or if it fails.
Drag through several values in the sandbox, verify the preview follows
the handle, and verify the setter receives the final value on release.
The [Fit cursor page](../fit/customize/fit.json) supplies a working renderer for cursor lean.

### Disposable live previews

For a page whose controls share a demo surface, declare a page-level argv
prefix. Windows uses `"live_preview": ["python3", "-IS", "{root}/longboard/customize/window-preview-client.py"]`.
Studio expands `{root}` in each argument and preserves the entire prefix. The provider owns
its demo surface, private state and cleanup. Updates must never reach the
active compositor or persisted settings.

- Start or update with `PREFIX SESSION KEY JSON`. Studio creates a fresh session
  ID on opening the preview. The first update opens the surface. An empty key
  and JSON null show the initial scene. JSON is one literal argv element.
- While dragging Studio coalesces candidates at 60 ms and allows one frame
  request in flight. Moving the handle updates the queued value while the timer
  continues. Completed frames for that numeric option appear during the drag.
  Changing the option, choice, or session invalidates outstanding frames.
  The response is one JSON object with `ok: true` and
  `image` pointing to a completed local image at a unique absolute path.
- An explicit replay appends `--replay`. The reply can include ordered
  `frames`, an array of local image paths sampled at 45 ms. Studio uses the
  still for reduced motion. Return `{"ok":false,"error":"…"}` on failure.
- Close with `PREFIX SESSION --close`. Closing, leaving the page or quitting
  discards the demo. The provider must also expire idle sessions after a client
  crash. Save uses the option's ordinary setter.

For a one-shot numeric renderer, use option-level `preview.argv` with
`{value}` and `{output}` as described above. A page-level provider already
covers all the settings it accepts.
