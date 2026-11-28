# BrOS Studio

Open `bro studio` or **BrOS Studio** in the launcher for the Showroom. Open a specific installed page with `bro studio bouncer`. Search matches option labels, help and choices across areas. Slash or Ctrl+F focuses search.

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
