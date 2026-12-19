# Adding a customization option

## Contract 2

For a migrated page such as [Arcade](../arcade/customize/arcade.json), declare each setting in the owner's page. The Drip example below describes a contract 1 page and keeps its existing Lingo card until migration.

1. Use `"contract": 2` and give the option a stable key, type, label, short help, default and preview. List choice values or supply a numeric minimum, maximum and step with `min`, `max` and `step`. Deck settings use the schema’s bounds and `x-scope`. Use `--all` on both writes and resets for personal choices. Preserve per-deck values.
2. Give the owner both `set` and `unset` argument lists. An option with its own setter needs its own unsetter. Others inherit the pair from `store`. For example, Arcade's volume uses `["bro","arcade","set","volume","{value}"]` and `["bro","arcade","unset","volume"]`. Use `{json}` when the owner expects JSON. Use `try` on the option or page for a temporary preview.
3. In `store.current`, list sources in order of precedence. Arcade reads `[["assignments","~/.config/hyprbro/arcade.conf","{name}"]]`. Each entry has a format, path and field. Formats are `json`, `toml`, `assignments`, `text` and `deck`. Use an empty path for the resolved deck. In sources, `{key}` keeps the whole key and `{name}` drops the page prefix. Without an explicit list, use `store.local` then `store.deck_key`.
4. Keep commands and phrases in the owner's `lingo.toml`. Remove migrated `[[setting]]` cards. Use `say` with `area` and `name` for exceptional spoken names and `aliases` for synonyms. A `control` of `"none: <reason>"` keeps a missing control visible to the audit. Omit the reserved `surface` field.
5. Regenerate the settings index and rescue files with `python3 -B lingo/tools/compile-settings.py` and `python3 -B lingo/tools/compile-rescue.py`. Run Lingo and Studio checks under the test guard. Verify the owner's allowed values and defaults, then save and reset across both interfaces.

## Contract 1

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
  crash. Keep uses the option's ordinary setter.

For a one-shot numeric renderer, use option-level `preview.argv` with
`{value}` and `{output}` as described above. A page-level provider already
covers all the settings it accepts.
