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
```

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
`bro whats new` uses the version in the active tree's `VERSION`.

The first token of `VERSION`, the Git tag, and the notes filename stay
numeric. To give a release a distinct name, add its canonical tag and
display name to [the display map](../update/display-names.json) before
assembling the notes. Leave the map empty to keep the numeric names.
The notes heading includes the canonical tag when an alternate name is
set. Keep already published notes unchanged.

## Updater integration after v2026.12.0

The updater reads historical notes from regular files in the signed
target commit and takes that release's own notes from its signed tag
message. It uses the same version range on check and after a successful
apply, exclusive of the installed version and inclusive of the offered
version. A missing historical file leaves the remaining notes available.

The published v2026.12.0 updater shows the offered release's signed tag
message on check. That installed updater is still in charge through
the end of its apply, so the first upgrade from it has no post-apply
notes. Once the new updater is running, it shows notes at both points.
