# Naming: moves are named for what they do or ask

User rule (2026-11-25): *"Bro doctor works better than bro pacer."* A move's name says what it **does** or what
it **asks** (`doctor`, `why`, `sup`, `spot`, `lift`, `send`, `lock`) — never an internal component name that means
nothing to someone who hasn't read the code. Component names stay as **hidden aliases** so scripts, hooks and
muscle memory keep working; the catalog, `bro what`, completions and the palette show only the friendly names
(an alias is offered once you've typed it: `bro pac<TAB>` still finds `pacer`).

## The table

| today (component name) | friendly move | why this name | kept as | how it's done now |
|---|---|---|---|---|
| `bro pacer` | **`bro border`** | it's the rotating rainbow border's driver (and its DisplayLink frame cap) | `pacer` | `lingo/bin/bro-border` → `pacer/bin/bro-pacer` |
| `bro fluid` | **`bro plasma`** | everyone calls it the plasma | `fluid` | `lingo/bin/bro-plasma` → `fluid/bin/bro-fluid` |
| `bro drip` | **`bro fx`** | window effects: drop-ins and the burn | `drip` | `lingo/bin/bro-fx` → `drip/bin/bro-drip` |
| `bro dropin` | **`bro boot`** | the boot screens | `dropin` | `lingo/bin/bro-boot` → `dropin/bin/bro-dropin` |
| `bro shelf` | **`bro bar`** | the top bar | `shelf` | `lingo/bin/bro-bar` → `topshelf/bin/bro-shelf` |
| `bro hooks` | **`bro crew`** | who's installed, who's on hold (the crew; bro voice) | `hooks` | `lingo/bin/bro-crew` → `core/libexec/bro-hooks` |
| `bro fit` | **`bro style`** (+ **`bro icons`**, **`bro cursor`**) | styles apps (icons, cursor, GTK/Qt, fonts); the two things people actually run get their own word | `fit` | `lingo/bin/bro-style` → `bro-fit`; `bro-icons` → `bro-fit icons`; `bro-cursor` → `bro-fit cursors` |
| `bro longboard` | **`bro deck`** | already the alias everyone uses | `longboard` | dispatcher alias (core) |
| `bro lingo` | — (hidden) | catalog tooling for developers, not a user move | `lingo` | hidden in the catalog |
| `bro session` | — (hidden) | plumbing the loader runs at login | — | hidden |
| `bro sendd` | — (hidden) | the Send daemon | — | hidden |

Kept as they are (already verbs/questions): `send` (send it), `spot` (spot me), `lift` (do you even lift),
`lock`, `peace` (peace out), `zone` (zone out), `bail`/`unbail`, `pin` (pin a version), `doctor`, `install`,
`update`, `uninstall`, `help`, `term`, `palette`, `what`, `why`, `how`, `where`, `keys`, `sup`, `oops`, `rig`,
`say`, `battery`, `heat`, `load`, `hogs`, `changes`, `undo`, `kill`.
The tutorial guide and desktop pet use `tutorial_guide` and `desktop_pet` in
[`core/product-names.json`](../core/product-names.json). Use `@tutorial_guide` and `@desktop_pet` as words
in Lingo sentence patterns. In a sentence like `bro turn NAME on` or `bro bring NAME back`, the current
name decides which character responds. For the guide this changes the Welcome preference. For the pet
it changes desktop presence. `bro little bro` opens the pet's settings and `bro set little bro ...` changes
them. `bro bruddy` starts the tutorial, and `bro set bruddy on` or `off` picks the guide's voice. Neither
name reaches the other character.

Scripts use `bro desktop-pet get enabled` and `bro desktop-pet set enabled on`, named for the role so a
rename never moves them. Saved choices keep their IDs: `bruddy.*` in `bruddy.json`, `bruddy-*` in Boombox,
and `lilbro` for the Welcome guide. Settings pages that still run `bro bruddy ...` are sent to the pet by
`page_argv` in [`core/lib/product_names.py`](../core/lib/product_names.py). Big Bro remains reserved.

For a rename, change the registry once and run `python3 -IB tools/product-names.py --write` in the
source checkout. Review the changed copy, regenerate the Lingo catalog and snapshots, and verify with
`python3 -IB tools/product-names.py --check`. The check covers text only. When the guide changes,
recapture both Welcome guide tiles on the hello screen in an isolated desktop and refresh
`welcome/customize/previews/guide-lilbro.jpg` and `guide-plain.jpg`. Keep the filenames stable.

## Why wrappers in lingo (for now)

The friendly names work today without touching anyone else's files: each is a 5-line executable in `lingo/bin/`
that `exec`s the component's CLI with the same arguments (one extra `exec`, < 1 ms). The catalog validates every
friendly move against the real CLI it wraps (`validate.files`), so drift is caught.

## Requests (to make it native)
- **Each component**: print usage with the friendly name (`bro plasma rebuild`, not `bro fluid rebuild`) and,
  when you adopt your catalog entry (`<comp>/lingo.toml`), keep `aliases = ["<component name>"]`.
- **core** (optional): if you'd rather not have wrappers, a friendly-name table in `bin/bro` next to `deck)
  sub=longboard` does the same; lingo would then drop its wrappers. Either way the names above are the contract.
