# HyprBro component contract (definitive)

What the code in `core/` actually does, as of round 2 (2026-11-25). Owner: core.
Anything not listed is not part of the contract. Additions are allowed; renames and meaning changes are not.

## 1. A component

A top-level directory with a `component.json`. Everything else is optional.

```jsonc
{
  "name": "drip",                 // = the directory name
  "title": "Drip", "description": "one sentence",
  "order": 60,                    // run order (ascending, then name). core = 0. Default 50.
  "plugin": true,                 // has a Hyprland plugin: Pin rebuilds it (section 6)
  "pacman": ["pkg", ...],         // required repo packages (one `sudo pacman -S --needed` for all)
  "optional_pacman": ["pkg"],     // installed when the repos have them, skipped otherwise
  "aur": ["pkg"],                 // via paru/yay when present, else listed for the user
  "optional": true                // its install may fail without failing the whole install (it is rolled back)
}
```
`bin/bro-<move>` adds `bro <move>` (git-style dispatch; core/libexec first, then components in order).
A `# bro-help: one line` comment in it shows up in `bro help`.
For a customization setting, follow the worked example in [Adding a customization option](ADDING-AN-OPTION.md).

## 2. Installed or not: the registry

`$HYPRBRO_STATE/installed/<comp>` — one small `key=value` file per installed component. **The only answer to
"is X installed?"** (`bro_installed X`, `bro hooks`).
- Written by `bro install` right after `hooks/install` succeeded; removed by `bro uninstall` after
  `hooks/install --uninstall`. `bro install --only X` is THE way to add a component later (core is implied);
  `bro uninstall --only X` takes one out (core stays).
- Seeded once from the old `installed.json` "components" list if the directory doesn't exist yet.
- `bro hooks register|unregister X` edits it without running hooks — only to migrate something installed by hand.
- `installed.json` is a summary regenerated from the registry.
- An optional component whose install failed is rolled back (`--uninstall`) and not registered.

**Holds** — `$HYPRBRO_STATE/hold/<comp>`: an installed component that gets no runtime hooks (emergency brake).
`bro hooks hold X [--reason …]` / `bro hooks release X`. Files containing `by=registry` are the registry's own
markers for not-installed components (a bridge for runners that only honor holds); `bro_held` ignores them.

## 3. Hooks

All optional executables in `<comp>/hooks/`, idempotent, never prompting (`HYPRBRO_YES=1` during install),
fast (< 2 s) unless noted. Exit 0 = ok.

| Hook | Who runs it | When / args |
|---|---|---|
| `install [--uninstall]` | `bro install` / `bro uninstall` only | user level, no sudo, 30 min timeout (builds). Order = component order (reverse for uninstall). |
| `install-root [--uninstall]` | `bro install/uninstall`, ONE `sudo` for all | root; back up what you replace to `/var/lib/hyprbro/backup/<comp>/` and restore on `--uninstall`. Skipped on re-runs when your tracked files are unchanged since the last successful run (`--force-root`). |
| `deck FILE` | runner | resolved deck JSON (`$HYPRBRO_DECK`) — `bro deck ride` |
| `send LEVEL` | send's own loop (per-component levels), same rule + batch as the runner once core/patches/send-one-batch.patch is in | `full-send` \| `chill` \| `locked-in` (your effective level) |
| `bail` / `unbail` | `bro bail` / `bro unbail` | 5 s timeout each; read `$HYPRBRO_SEND` in unbail |
| `doctor` | `bro doctor` | print ONE line; exit 0 ok, 1 degraded, 2 broken (10 s) |
| `rebuilt` | `bro pin rebuild` | after Pin installed a fresh build of a plugin component (e.g. point the fragment at it) |
| `lift` | lift | benchmark scenarios |

**The runner** (`bro_run_hook HOOK ARGS…` in bash, `bro hooks run HOOK ARGS…` from anything else) runs a
runtime hook in every component that is **installed (registered), not on hold, and has the hook**, in order;
one failure doesn't stop the others; it refuses `install`/`install-root`. Runners written in another language
iterate `bro hooks list HOOK` (one directory per line) instead of all directories, give each hook
`HYPRBRO_BATCH=1`, and end with `bro hooks commit` (one reload or one round of evals — §5) unless they were
themselves called inside a batch (`HYPRBRO_BATCH` already set).
LongBoard uses `bro_run_ride` for full Deck changes. Its painters run side by side and write files: LongBoard (then
Kickflip, which reads its wallpaper list), Top Shelf, Drip, Pacer, Send, Drop In's startup background, and Fit as far
as the pointer and its fragment. Once all of that is on disk, everything a person sees changes at one moment. On
Halfpipe `bro_ride_commit` sends `core/lib/deck-switch.lua`: the compositor takes the rewritten fragments' values and
the pointer in one frame, the one that brings the shell's new bar and wallpaper (`longboard/lib/longboard/moment.py`),
and `reload.log` says `switch <- who`. When it declines, and on stock Hyprland, the ride reloads as before. So a deck
hook writes and queues its fragment and sends the compositor nothing itself. What changes inside programs comes next:
Fit's icons and app colors, Fluid, Lingo, Rain and Welcome. The command returns there. LongBoard's
remaining shell settings (`--finish`), Drop In's entrance artwork and the hooks for helper windows follow in `bro_finish_ride`, detached and at low priority
(`$HYPRBRO_STATE/ride-finish.log`). A newer ride takes over an older one's leftovers, and `ride.unfinished` lets the
next sign-in complete a ride a restart cut short. Without a session, during a staged update or with
`HYPRBRO_RIDE_SYNC=1` everything finishes before the command returns and failures count in its exit status. A
component with a deck hook that `bro_run_ride` does not know makes the whole ride run in component order.

**Self-guard** (recommended for every runtime hook, required if you can be called directly):
`. "$HYPRBRO_ROOT/core/lib/hooks.sh"; bro_installed <comp> || exit 0`.

### Environment every hook gets
`HYPRBRO_ROOT` (repo), `HYPRBRO_CONFIG` (`~/.config/hyprbro`), `HYPRBRO_STATE` (`~/.local/state/hyprbro`),
`HYPRBRO_LIB` (`~/.local/lib/hyprbro`), `HYPRBRO_HYPR` (`~/.config/hypr`), `HYPRBRO_RIG` (rig.json, may not exist),
`HYPRBRO_DECK` (resolved deck, may not exist), `HYPRBRO_SEND` (current level), `HYPRBRO_COMPONENT`,
`HYPRBRO_COMPONENT_DIR`. During install also `HYPRBRO_ADOPT` (0/1), `HYPRBRO_RUN_STAMP`, `HYPRBRO_YES`. Inside a
runner batch `HYPRBRO_BATCH=1`. Root hooks get `HYPRBRO_USER`, `HYPRBRO_USER_HOME` and the user's paths.
- `HYPRBRO_DRY_RUN=1` + `HYPRBRO_IN_JAIL=1`: you run inside the dry-run jail (overlays over $HOME and system
  dirs, live sockets hidden, `sudo`/`pacman -S`/`systemctl`/`hyprctl`/… are recording shims). Plain file writes
  are fine (they become the plan); skip builds (print "would build"); root hooks: write via temp + rename, copy
  with `cp --preserve=mode,timestamps` (not `cp -a`), never edit a root-owned file in place.
- `HYPRBRO_NO_LIVE=1`: set by every test and the jail — never talk to the live session.
- **`bro_env_sane`**: every XDG_* dir and `HYPRBRO_{CONFIG,STATE,LIB,HYPR}` must be under `$HOME`, or the runner,
  the dispatcher, the installer and Bail refuse to run hooks (a half-sandboxed environment once wrote into a
  real ~/.config). Exempt: the jail, `HYPRBRO_ALLOW_SPLIT_HOME=1`. Tests start from `env -i`.

## 4. Files: manifests

Use the helpers (core/lib/hooks.sh) for everything you put in `$HOME`; they record it in
`$HYPRBRO_STATE/manifest/<comp>.tsv` (`sha256 \t kind \t path`, kind = file | dir | fragment | link | restore):
- `bro_put SRC DST [MODE]`, `bro_put_text DST`, `bro_put_link TARGET LINK` — identical → nothing; unchanged since
  we put it → replaced; **edited by the user → kept**, new version as `DST.hyprbro-new`; someone else's file →
  backed up and **restored on uninstall**.
- `bro_unput_all` — your `--uninstall`: removes exactly what you put (edited files kept and listed), restores
  backups, removes dirs you created when empty. A dir that still holds another component's files is retried by
  every later `bro_unput_all`, so the last one out removes it (any uninstall order).
- `bro_mkdir DIR…` — `mkdir -p` that records the dirs it created, for dirs your own code (python, a daemon)
  fills later; `bro_write`/`bro_install_file` record the parent dirs they create the same way.
- Safety net: after your `install --uninstall` succeeds, the installer runs `bro_unput_all` for you if your
  manifest still exists — so a forgotten fragment/file/dir goes too and a later full uninstall doesn't run your
  hook a second time. (Still call it yourself: that's what a direct `hooks/install --uninstall` relies on.)
Uninstall must leave `$HOME` byte-identical (checked by core's tests for core/pacer/fluid and by `make test-system`
for everyone).

## 5. Hyprland fragments

`~/.config/hypr/hyprbro/<NN>-<comp>.lua`, written with `bro_fragment NN COMP < lua` (luac-checked: a broken one is
refused and the old kept), removed with `bro_remove_fragment COMP`. Rules:
- The fragment's `<comp>` part must be your component name: **no fragment may exist for a component that isn't
  installed** (core's own: `05-rig`, `49-legacy-burn`).
- Loaded by the core loader with `loadfile` + `pcall` in NN order, after the base config, before `local/`;
  skipped entirely while bailed. Lua 5.5 (for-loop variables are const). Guard plugin options with
  `hl.get_config("plugin.x.y") ~= nil`. Don't rely on an `hl.timer` at load (`--verify-config` crashes on
  timers in 0.57.2; the loader stubs it there). To take over a base key: `hl.unbind(keys)` first.
- **Plugins**: `HyprBro.load_plugin("<comp>")` (picks the build made for the RUNNING Hyprland from
  `$HYPRBRO_LIB/<comp>/current` + `builds`, else refuses with a reason), or `hl.plugin.load(path)` — both go
  through the gate: refused while bailed, benched after a crash, or on a Hyprland not in Pin's allowlist.
  Never point a fragment at a build that doesn't exist (no build → no fragment).
- Also available: `HyprBro.rig` (`{tier, caps}`), `HyprBro.bailed`, `HyprBro.benched`, `HyprBro.status`.
- **Reloads** (Hyprland 0.57.2 reloads once per inotify event in a watched dir, no debounce): the loader watches
  `local/` and `$HYPRBRO_STATE/reload/`, which only ever holds `stamp` (rewritten in place = exactly one
  reload). The fragment dir is NOT watched. Never create/rename/delete anything in `reload/`.
  `bro_fragment`/`bro_remove_fragment` request a reload when a fragment really changed: standalone it happens at
  once; inside a batch (`HYPRBRO_BATCH=1`: every runner hook) they append your name to
  `$HYPRBRO_STATE/reload.pending` (outside the watched dir) and the batch ends with ONE reload. If you write
  fragments yourself: `bro_reload_request` (bash), or inside a batch append your component name as a line to
  `$HYPRBRO_STATE/reload.pending` (append, don't truncate: the names show up in the log); outside a batch
  `bro hooks reload`.
- **Live evals** (`hyprctl eval dofile(<fragment>)` — cheaper than a reload for a pure `hl.config` fragment):
  inside a batch don't eval; append the fragment's absolute path to `$HYPRBRO_STATE/reload.evals` (bash:
  `bro_reload_eval FILE`) when it changed. At the batch end a pending reload wins and drops the queue (the reload
  runs every fragment); otherwise each queued fragment is evaluated once. **One batch = at most one reload OR one
  round of evals.** Core evaluates only when live is allowed (same rule as `env.live_allowed()`:
  never with `HYPRBRO_NO_LIVE=1`; a sandbox HOME only with `HYPRBRO_HYPR_SIG`).
- `$HYPRBRO_STATE/reload.log` / `bro hooks log [N]`: one line per batch end or standalone reload — `reload <- who
  asked`, `eval N: files`, or `reload <- … (+N queued evals dropped)`. `make test-system` asserts ≤ 1 line per
  deck ride and Send level change.
- **Fragment index** `$HYPRBRO_STATE/fragments.list`: the loader reads the fragment names from it (no `ls` per
  config parse). core rewrites it on every core-helper fragment change, every batch end, install/uninstall and
  `bro hooks reload|commit`. A NEW fragment file you create yourself is only seen after one of those — create it
  with `bro_fragment`, or inside a batch (the commit re-indexes).

## 6. Plugin components (`"plugin": true`)

Provide `make build` and `make install`. Honor `PREFIX`, defaulting to `$HYPRBRO_LIB/<comp>`. Install a
per-build `<name>-<hash>.so` and write its file name to `current` atomically. Make `install` depend on
`check-install` to validate the exact binary before publishing it. `core/lib/check_plugin.sh SO` checks
exports, headers against installed Hyprland, and symbol resolution. Run optional developer tests through
`tools/testguard run`.

After a Hyprland upgrade, Pin's pacman hook runs `make build` and `make install PREFIX="$HYPRBRO_LIB/<comp>"`
as the user from a snapshot of the committed HEAD. It records the build in `$HYPRBRO_LIB/<comp>/builds`
(`file \t hyprland-commit \t version \t time`), then runs your `hooks/rebuilt`. A Hyprland minor not in
`core/pin/versions.lock` (`allow 0.57`) → nothing is built and the loader keeps plugins off. Crash sentinel
(optional): one line per process in `$HYPRBRO_STATE/armed` (format of hypr-burn's safety.cpp) — the loader uses
dead entries as crash evidence and attributes them.

## 7. Rig, deck, levels
- Rig: `$HYPRBRO_RIG`. `caps.*` = what the machine can have; `now.*` = this second. Read
  with `bro_rig '<jq>' <default>`; always work without it.
- Deck: `$HYPRBRO_DECK` ([deck schema](../longboard/schema/deck.schema.json)); `bro_deck '<jq>' <default>`.
  A hook that asks for many plain keys calls `bro_deck_read` first: one jq for all of them.
- Python started from a hook: `bro_py FILE ARGS` uses the compiled copy a release carries (`python3 FILE` never does).
- Send levels: `full-send` (everything) · `chill` (cheaper: fewer frames, shorter tails) · `locked-in` (off).

## 8. Bail
`bro bail` (self-contained, works with nothing else working): marker `$HYPRBRO_STATE/bailed` → reload (no
fragments, no plugins) → stop `cursor-fluid.service` + `hyprbro-fx-*.service` → every installed, not-held
component's `hooks/bail`. An always-running effect service should be named `hyprbro-fx-<name>.service`.

## 9. American spelling
Everything in the repo is American English: docs, comments, user-facing strings, config keys and identifiers
(color, center, behavior, gray, neighbor, catalog, license, judgment, math, -ize, traveled/canceled/labeled).
- Fix whole words: `python3 -I core/tools/amspell.py --fix PATH…`. Identifiers and keys
  (`colour_scheme`, `fitColour`) need a coordinated rename: producer, every consumer, tests, and the live config.
- **`make test` checks it** (suite `spelling`: `core/tools/spellcheck.py` over every tracked file, including the parts
  of `snake_case`/`camelCase` identifiers that the whole-word scan can't see). It fails on any hit that isn't in the
  allowlist.
- Allowlist `core/spelling-allow.txt` (`PATH-GLOB word…`): only for names owned by someone else that must stay as
  upstream spells them (e.g. Limine's `interface_branding_colour`, `randomise_memory`). Add your upstream names
  there, with a comment saying whose they are.
- Synced trees (pacer/, fluid/) take their fixes from upstream (`tools/sync-from-src`). Files imported from the
  live config are fixed on import (`core/tools/sync-from-live` runs amspell on every verbatim copy).

## 10. What runs from where: the release, and `bro dev`
**Decision (round 4):** what runs by itself on a machine runs a **release**, never the working tree. That covers
services, timers and path units, the `bro` on your PATH, and the hooks they start. A release is a snapshot of
committed HEAD in `$HYPRBRO_LIB/release/<commit>/`, behind a stable symlink `release/current`, with the previous
one kept for `bro release rollback`. Both share disk space with each other and the checkout, and older
ones go once an update has finished (`core/lib/release_store.py`). Files no PC reads, such as tests, are listed in
`core/update/not-installed` and stay in the repository. Why: a restart (a crash, a login, a test, `systemctl restart`) loads
whatever its code dir holds at that instant. From a checkout that agents are editing, that can be a half-saved
file. That's how Send's daemon went down once, and how a live `bro install` exited 2 without a word on
2026-11-25. A release only changes through an explicit step: `bro release` (after you commit), `bro update`
(pull → release → install from it), or `bro install`.
- `~/.local/bin/bro` → `release/current/bin/bro`. The dispatcher runs as `release/current` (the stable path, never
  the commit dir), so paths it writes into units, fragments or /etc stay valid across releases.
- `bro dev MOVE …` (or `HYPRBRO_ROOT=<checkout> bro …`, or `bin/bro …` inside the checkout) runs the working
  tree, for development. `bro dev` alone says which checkout and which release.
- **Services**: write `ExecStart=` / `Environment=HYPRBRO_ROOT=` with `$(bro_release_root)` (release/current,
  or the checkout before the first release), and list your units in component.json, e.g.
  `"services": ["hyprbro-sendd.service"]`. `bro release --restart` / `bro update` / `bro install`
  (when the release changed) `try-restart` exactly those. A unit with its own start condition (`ExecCondition=`)
  goes in `"services_on_demand"` instead: the 12.4 updater checks a new release's `"services"` by its own rules
  and reports such a unit as a problem when it rightly did not start. Compiled daemons you install into `$HYPRBRO_LIB/<comp>`
  (fluid, bouncer, zone) are already installed copies. Keep them that way, and when they call `bro`, call
  `~/.local/bin/bro`, not `$HYPRBRO_ROOT/bin/bro`.
- Don't hand paths inside `release/<commit>/` to anything long-lived. Use `$HYPRBRO_ROOT/...` (= release/current
  when a service or plain `bro` runs you) or copy the file into `$HYPRBRO_LIB/<comp>` / with `bro_put`.
- `bro_repo` gives the checkout (a release's `.hyprbro-release` records `from=`). Use it for git operations, never
  `$HYPRBRO_ROOT`.
- A release excludes `*/shots/` and `docs/perf/`; everything else committed is in it (wallpapers, assets).
- Errors: `bro install` traps ERR. Whatever stops it prints file:line, the step and the command (tested by
  core/test/t_errtrap.sh). Write your hooks to fail loudly too: `set -euo pipefail` plus `bro_die` with a reason.
