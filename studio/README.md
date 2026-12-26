# BrOS Studio

Open `bro studio` or **BrOS Studio** in the launcher for the Showroom. Open a specific installed page with `bro studio bouncer`. Search matches option labels, help and choices across areas. Slash or Ctrl+F focuses search.

Studio has the settings a preview can show. Every other setting is in Toggles (`bro toggles`), the same program with a different front page. Each page file says which window has each setting ([how](../docs/ADDING-AN-OPTION.md#studio-or-toggles)). Search in either window finds both and opens the right one.

A page can keep every setting on one scroll beside a live stage. Add `one_page` to its Customize page. `stage` names a file in `studio/ui/stages/`, `poster` is the Showroom picture, and `groups` lists each heading with its control keys. A nested list shares a row. A key written `page.key` shows another page's control, which stays with its owner and its store. `needs` dims a control and gives a short reason while another setting makes it irrelevant. On and off pairs show as one switch, choices as picture tiles from `preview.tile`, numbers as sliders. Pointing at or focusing a control asks the stage to act it out. A click saves through the owner command, and Undo steps back through the changes. Little Bro uses this form. `bruddy/tools/stage.py` draws him with the desktop renderer, one frame per request, so a hidden window draws nothing. `bruddy/tools/stage-tiles.py` renders his tile pictures.

A page about hardware some PCs don't have says so with `needs_pc`: `{"battery": "This PC has no battery"}`. Without a battery the page is out of the lists, and a search shows its name with that sentence.

In All controls, a name opens the page itself. A page with grouped main controls opens its group. Every other page opens in the editor with all of its settings listed beside the preview. Search offers a page first when its name is typed, and a result opens with one click. Back returns to where the page was opened from.

A Customize page can list its most-used single-choice, toggle and slider keys in an ordered `main_controls` array. Opening any of those settings shows the whole group. Changes apply on selection or slider release. Undo or Ctrl+Z restores the previous setting through the owner command. The details button lists the rest. Set `main_actions` to true to include the page’s action buttons and their previews, as Big Bro does in Toggles. Toggles can supply `summary.on` and `summary.off` for the preview.

Privacy and Updates, both in Toggles, and Notices share this grouped editor. The details button opens the original page index, including individual editors and resets. Privacy uses the saved choices reported by the shell. The Updates page reads the updater’s cached result and runs a check only on request. Notices shows the desktop’s own cards on your wallpaper, in the selected corner, for the time they really stay. Pointing at a choice shows it. After a minute without a change the picture holds still.

For an available Stable release, **Install** starts the existing `bro update` operation in a transient user service. Toggles reads the job while Updates is open. Closing Toggles leaves the worker running. On a metered connection, Toggles asks before starting the download. The estimate uses the compressed objects from the check and the signed sizes of external package files. A check with no measurement or an intermediate release shows **Size unknown**. **Restart** opens Peace Out.

Beside the editor, the list starts with the settings that always count. The picked thing's own settings follow under its symbol and color, and everything that belongs to something else waits in one closed group at the end, still editable. Search finds all of it, and a result that belongs to something else offers to switch to that. A page declares this with [`for`](../docs/ADDING-AN-OPTION.md#a-setting-that-belongs-to-one-choice).

Select a choice to inspect its preview. **Save** uses the same setter as Customize. **Try it** starts the owner's Try command or shows the owner's rendered loop in a demo window. A try ends after 15 seconds unless you pick **Keep it**. **Undo** restores an option changed during this visit to its page. On a one-scroll page and on a page with `try_on`, the steps wait while you look at another page. Multi-select controls add or remove one member. **Deck default** uses the option's unset command. **Machine defaults** requests confirmation before restoring the page's overrides.

`bro studio check` audits source coverage and exits 1 while gaps remain. The [worked example](../docs/ADDING-AN-OPTION.md) walks through adding an option. Run `bro studio check --json` for the current findings and the verification status of each preview. Runtime verification requires matching captures at both supported window sizes.

Studio needs Qt Quick, Quickshell, Python and the shared Welcome library in the BrOS checkout. It reads installed contract-1 pages and the same built-in fallbacks as Top Shelf. The component install hook adds the launcher entry.

Contract-1 pages can supply live values through `store.get`. Its JSON object takes precedence over the local file and the resolved deck. Studio refreshes it after an action and displays any error from the owner. Use `type: "readonly"` for facts. Use `confirm` for changes or actions that require confirmation and `collapsed: true` for optional sections that start closed.

Text fields accept `pattern`, `validation_message` and `max_bytes`. The optional `format` can be `color`, `color-alpha`, `color-list` or `json-object`. Color fields offer a picker. Studio sends an ordered array for a color list and an object for a JSON field. Set `max_items` to bound a color list. `picker: "image"` opens a file chooser and fills the text field.

Lock choices open on their idle poster. Rest on a choice for five seconds to
see playing, alerts, password entry, and a simulated rejection. The dots track
the displayed state. Less Motion keeps the lock preview still and makes motion
clips available through Play. Numeric controls show the candidate while dragging.
On pages with a disposable live preview, **Save** saves the candidate and
**Close live preview** discards the demo.

## The real thing in the page

On a page with `guest` (Lock screen, Passwords, Screensaver, Shutdown, Fonts and icons, Terminal, Arcade), the big picture is the program itself. From the first such page until it closes, Studio is also a small Wayland compositor (`GuestHost.qml`), and the page's command is its only client (`Guest.qml`). The program draws in its own window, and that window is the picture. It takes the pointer and the keyboard, so the lock screen's slider slides. Fonts and icons hosts an app window instead (`guest_app`): a real GTK file window that wears the font, theme or icons under the pointer (`fit/customize/window.py`). Terminal hosts kitty with a real shell in it (`guest_glass`, `lingo/lib/lingo/preview.py`); its few words are typed for you. Escape gives the keys back. Home Base has a window of its own (`toggles/HomeBase.qml`) and hosts the lock screen there the same way.

Studio writes one JSON object a line to the program's input: `{"show": KEY, "value": VALUE}`, the option in hand and the choice under the pointer or the number under the slider. A `null` value means the saved one. The newest line wins, at most one every 16 ms. When the input ends, the program ends.

The picture and the program stop after a minute without a touch and go on at the next move. Nothing runs once the page is closed. Until the program has drawn, or on a machine that would draw it in software, the page shows its pictures.

## Trying on

On a page with `try_on` (Top Shelf, Mouse effects, Plasma, Cursor, Wallpaper, Windows, Drip, Kickflip, Energy and Low HP), a change plays on the real desktop at once and nothing is saved. **Keep** saves everything that is being tried in one step. **Put back**, Escape, leaving the page or closing Studio goes back to the saved settings. So does a crash, because the owner holds the trial only while its helper is connected. A Deck change or a save from anywhere else ends it as well.

**Toggles → Studio → Live changes** (`bro studio set changes try|now`, also in the page's ••• menu) picks between **Try it on first** and **Apply right away**. The second saves 350 ms after the last touch and offers **Undo**.

`Fitting.qml` starts the page's helper when the page opens and closes its input when the page goes. Both sides write one JSON object a line, and every line gets one answer.

| Studio says | the helper |
|---|---|
| `{"hello": true}` | says whether it can play changes: `live`, and `why` when it cannot |
| `{"wear": {"KEY": VALUE}}` | puts these on top of what is worn. `null` means as if never set |
| `{"off": true}` | takes everything off |
| `{"keep": true}` | saves the whole outfit in one step and returns a `receipt` |
| `{"undo": RECEIPT}` | puts back exactly what that receipt replaced |

An answer has `ok`, and `error` when something was refused. `worn` maps every setting that differs from the saved one to `{"saved", "now"}`. `picked` lists the ones a person chose, in order, since a preset moves more than one. `{"ended": true}` arrives unasked when the owner has already gone back to what is saved.

While a slider moves, Studio sends its newest value at most every 32 ms and updates the page at most once a frame.

On a one-scroll page (Top Shelf) pointing is enough: the choice under the pointer is on the real bar until the pointer leaves it. A choice that moves the windows would move its own tile away, so the ones listed in the page's `on_click` show a picture first and wait for the click.

| Studio says | the helper |
|---|---|
| `{"peek": {"KEY": VALUE}}` | shows this on top of what is worn, without putting it on. `null` ends it |
| `{"unset": "KEY"}` | goes back to the Deck's own, where `null` is one of the choices |
| `{"copies": true}` | tells the bar that Studio is about to copy it off the screen, which it does to show it large. That one capture then does not light the red dot. A long copy says so again twice a second |
| `{"play": {"KEY": VALUE}}` | makes what this setting is about happen once: the island opens with a card, or a notification arrives. `ok` is false when it can't, and the page shows its picture. The page's `plays` lists the settings that need it |

### The stage

A window page has a stage beside its choices, and the windows on it are real. `studio/ui/Stage.qml` opens one or two sample windows of Studio's own and tells the helper their titles and places. The compositor holds them there, one drawn as the window in use and one behind it. Everything a person tries on lands on these two and on every other window at the same time. Drip plays on a sample that closes or opens. For Kickflip the desktop turns to the one beside it and back. A person's own windows are never opened or closed.

| Studio says | the helper |
|---|---|
| `{"stage": {...}}` | holds the samples at these places, and answers `staged` |
| `{"stage": null}` | lets go of them |
| `{"play": "turn"}` | turns the desktop to the one beside it and back |
| `{"play": "swoop"}` | carries the front sample aside and back |

`longboard/lib/longboard/tryon.py` is the helper for all three pages. `core/lib/trial.lua` is the trial itself, inside the compositor: a table of what is worn over what is saved. It checks five times a second that the helper is still running, and puts every value back in one step when it is not, without Studio and without a reload. A save, a Deck change or a power level that sets one of the same values ends the trial first. A config reload starts from the saved files and has no trial in it.

An answer from this helper also has `stands`: the colors a blank color setting stands for, so the page can show them.

### Moving tiles

A tile's `reel` is a recording of the real effect: one JPG with its frames stacked, 300 × 86 each. `Reel.qml` moves that picture behind a window one frame high, so a page full of tiles decodes each file once. The tile under the pointer and the picked tile play. The others rest on their `rest` frame, which is chosen to show what makes that effect different.
