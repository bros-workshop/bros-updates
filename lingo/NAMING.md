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
Reserved, not used: `big bro`, `lil bro` (IDEAS.md).

## Why wrappers in lingo (for now)

The friendly names work today without touching anyone else's files: each is a 5-line executable in `lingo/bin/`
that `exec`s the component's CLI with the same arguments (one extra `exec`, < 1 ms). The catalog validates every
friendly move against the real CLI it wraps (`validate.files`), so drift is caught.

## Requests (to make it native)
- **Each component**: print usage with the friendly name (`bro plasma rebuild`, not `bro fluid rebuild`) and,
  when you adopt your catalog entry (`<comp>/lingo.toml`), keep `aliases = ["<component name>"]`.
- **core** (optional): if you'd rather not have wrappers, a friendly-name table in `bin/bro` next to `deck)
  sub=longboard` does the same; lingo would then drop its wrappers. Either way the names above are the contract.
