# What's new

Add one TOML file per change in `pending/`. Name the file for the change.
The assembler uses filename order within each group. Everything small
appears together in the closing section.

A big feature uses this shape.

```toml
type = "feature"
heading = "A feature name"
lines = ["What you can do with it.", "What you will see or how it works."]
reach = "bro example or SUPER+X → Customize"
tldr = "The gist, in up to 60 characters."
```

The `tldr` line is optional. It goes under the heading, and into the
TL;DR beside the notes.

A smaller change uses one line.

```toml
type = "small"
text = "What changed and where to find it."
```

The release cut checks the entries and assembles their text.

```sh
python3 -IB core/lib/whats_new.py check
python3 -IB core/lib/whats_new.py assemble 2026.12.1 > /path/to/tag-notes.txt
```

Include that exact text as `core/whats-new/releases/2026.12.1.txt` in the
release tree and use the same file for the signed tag message. Retire
only the pending entries shipped in that release. Keep prior release
files in the tree so updates can show releases a person skipped.
`bro whats new` starts with the version in the active tree’s `VERSION`.
When the last completed update skipped releases, it includes those notes
in reverse order by date. A pending offer can replace `reading.json`, so
the installed reader checks the completed switch first. If it cannot
confirm the previous release, it uses saved notes that match the active
version or shows that version alone.

To check a single file, use `bro what changed in 2026.12.1`. To check how
readers find it, see [Find a change from an earlier release](../../docs/UPDATES.md#find-a-change-from-an-earlier-release).

The first token of `VERSION`, the Git tag, and the notes filename stay
numeric. To give a release a distinct name, add its canonical tag and
display name to [the display map](../update/display-names.json) before
assembling the notes. Leave the map empty to keep the numeric names.
The notes heading includes the canonical tag when an alternate name is
set. Keep already published notes unchanged.

## Writing the notes yourself

The notes are a plain text file. People read it while BrOS updates, word
for word, with your line breaks. See how a draft looks at any time:

```sh
bro preview the update notes ~/draft.txt
```

Toggles opens on Updates with your draft as the offer. Press Install there
to play an update. The terminal plays one too. Nothing is installed, and
the preview ends when you press Enter.

- The first line, with an empty line under it, is the name of the release.
- A heading is a short line at the left edge, up to 60 characters, with its
  text indented under it. The first heading is the big one.
- Two headings or more make a TL;DR beside the notes in Studio, in the same
  order. Clicking a heading there scrolls to it. To say the gist, write one
  short line right under the heading:

  ```
  The clock on the bar
    TL;DR: Type a time the way you like it. The bar copies you.
    Write the clock your way. Type an example in Toggles → Clock.
  ```

  Up to 60 characters reads best. Studio shows that line in the TL;DR and
  leaves it out of the text beside it. A terminal shows it where you wrote
  it. Without one, the heading stands alone.
- A file holds 100 lines and 8,192 characters. The release refuses more, so
  nothing is ever cut.
- Lines up to 79 characters stay whole in a terminal. Up to about 75 reads
  best in Studio.
- Indent with spaces.

## How the updater reads them

The updater reads historical notes from regular files in the signed
target commit and takes that release's own notes from its signed tag
message. It shows the releases after the installed one, up to the offered
one, newest first. A missing historical file leaves the remaining notes
available. `core/lib/update_notes.py` keeps and shows them.
