# BrOS Studio

Open `bro studio` or **BrOS Studio** in the launcher for the Showroom. Open a specific installed page with `bro studio bouncer`. Search matches option labels, help and choices across areas. Slash or Ctrl+F focuses search.

A page can keep every setting on one scroll beside a live stage. Add `one_page` to its Customize page. `stage` names a file in `studio/ui/stages/`, `poster` is the Showroom picture, and `groups` lists each heading with its control keys. A nested list shares a row. A key written `page.key` shows another page's control, which stays with its owner and its store. `needs` dims a control and gives a short reason while another setting makes it irrelevant. On and off pairs show as one switch, choices as picture tiles from `preview.tile`, numbers as sliders. Pointing at or focusing a control asks the stage to act it out. A click saves through the owner command, and Undo steps back through the changes. Little Bro uses this form. `bruddy/tools/stage.py` draws him with the desktop renderer, one frame per request, so a hidden window draws nothing. `bruddy/tools/stage-tiles.py` renders his tile pictures.

In All controls, a name opens the page itself. A page with grouped main controls opens its group. Every other page opens in the editor with all of its settings listed beside the preview. Search offers a page first when its name is typed, and a result opens with one click. Back returns to where the page was opened from.

A Customize page can list its most-used single-choice, toggle and slider keys in an ordered `main_controls` array. Opening any of those settings shows the whole group. Changes apply on selection or slider release. Undo or Ctrl+Z restores the previous setting through the owner command. The details button lists the rest. Set `main_actions` to true to include the page’s action buttons and their previews, as Big Bro does. Toggles can supply `summary.on` and `summary.off` for the preview.

Privacy, Updates and Notices share this grouped editor. The details button opens the original page index, including individual editors and resets. Privacy uses the saved choices reported by the shell. The Updates page reads the updater’s cached result and runs a check only on request. Notices uses the selected corner’s artwork and the notification service’s base durations.

For an available Stable release, **Install** starts the existing `bro update` operation in a transient user service. Studio reads the job while Updates is open. Closing Studio leaves the worker running. On a metered connection, Studio asks before starting the download. The estimate uses the compressed objects from the check and the signed sizes of external package files. A check with no measurement or an intermediate release shows **Size unknown**. **Restart** opens Peace Out.

Select a choice to inspect its preview. **Take it for a spin** starts the owner's Try command or shows the owner's rendered loop in a demo window. A spin times out after 15 seconds. **Keep it** saves through the same setter as Customize. **Go back** restores an option changed during this visit to its page. Multi-select controls add or remove one member. **Deck default** uses the option's unset command. **Machine defaults** requests confirmation before restoring the page's overrides.

`bro studio check` audits source coverage and exits 1 while gaps remain. The [worked example](../docs/ADDING-AN-OPTION.md) walks through adding an option. Run `bro studio check --json` for the current findings and the verification status of each preview. Runtime verification requires matching captures at both supported window sizes.

Studio needs Qt Quick, Quickshell, Python and the shared Welcome library in the BrOS checkout. It reads installed contract-1 pages and the same built-in fallbacks as Top Shelf. The component install hook adds the launcher entry.

Contract-1 pages can supply live values through `store.get`. Its JSON object takes precedence over the local file and the resolved deck. Studio refreshes it after an action and displays any error from the owner. Use `type: "readonly"` for facts. Use `confirm` for changes or actions that require confirmation and `collapsed: true` for optional sections that start closed.

Text fields accept `pattern`, `validation_message` and `max_bytes`. The optional `format` can be `color`, `color-alpha`, `color-list` or `json-object`. Color fields offer a picker. Studio sends an ordered array for a color list and an object for a JSON field. Set `max_items` to bound a color list. `picker: "image"` opens a file chooser and fills the text field.

Lock choices open on their idle poster. Rest on a choice for five seconds to
see playing, alerts, password entry, and a simulated rejection. The dots track
the displayed state. Less Motion keeps the lock preview still and makes motion
clips available through Play. Numeric controls show the candidate while dragging.
On pages with a disposable live preview, **Keep it** saves the candidate and
**Close live preview** discards the demo.
