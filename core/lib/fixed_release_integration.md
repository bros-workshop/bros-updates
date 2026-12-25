# Fixed-release transition hook contract

The first freeze uses the existing protocol-1 stable updater. The legacy
controller authorizes the candidate tag and creates its Snapper checkpoint.
Its candidate core root hook copies the hook and bootstrap into a private
root directory. The bootstrap copies a checkout-only bundle from the
controller's shallow Git ref and verifies it using the root-owned
`/etc/skel/.config/hyprbro/updates/allowed_signers` and the pinned field
fingerprint `SHA256:p+Oq1wmk2O2q7QEQlfxt47inRU8NRDkmRlkiPbUaVnA`. It compares
both launched files with the authenticated Git objects. This initial sudo
launch is the one-time trust boundary on the legacy desktop.

The authenticated bootstrap checks the signed predecessor list, the actual
Noctalia inventory against the signed profiles for that exact predecessor and the pre-update
Snapper checkpoint. It copies the chosen lock, package and repository
databases out of the signed Git tree. It verifies the immutable stage before
installing the authenticated verifier and recovery tools in
`/usr/lib/bros/fixed-release`. The final staged desktop refresh then calls the
installed bootstrap to commit packages through the root-owned verifier. The
ordinary core root modifications are skipped during this transition.

A root service waits for the legacy controller to exit and compares the
actual active release and legacy completion record with the authorized tag,
candidate and predecessor. A boot service performs the same check after a
restart. An interrupted package transaction is restored from the protected
checkpoint. The desktop updater owns restoration of its managed desktop files
and release pointer. The root recovery evidence survives restoration of the
older desktop and discovery when the old success record has no snapshot
number. The legacy mutable package installer refuses new package batches
after provisioning.

The helper uses x86-64, libalpm 16, Python 3.11 or later, Git with SSH
signature support, ssh-keygen, zstd, pacman-conf, systemd and coreutils sync.

## Preparing the signed candidate

Use `core/tools/fixed-release-stage.py candidate` with the reviewed oz5
source DB pins, the exact lock and the qualified Qoopa archive. Provide the
reviewed oz5 Arch archive date via `--arch-date 2026-11-26` and the qualified
factory evidence via `--lexar-supplement PATH/lexar-welcome.json`. The tool
checks both against the factory pins. Add each
qualified public predecessor with
`--public-predecessor v2026.11.N=FULL_PUBLIC_COMMIT`. The field commit is
included automatically. Review and commit the generated `core/update`
overlay to the clean public candidate before signing. It contains the
manifest, exact predecessor list, eight database profiles, the supplemental
Lexar Welcome `extra` databases, lock and Qoopa archive. For the five
qualified public predecessors, the bootstrap checks the exact root-owned
installer bundle and its two revision markers under
`/var/lib/bros-install/media`. The retained oz5 bundle selects the regular
profile. The retained signed Lexar bundle at
`3227e9d06a7b4f8fae2c03dbe8c7d67fe9898e6a` selects the supplement when Welcome
is installed. The private oz5 field predecessor selects the regular profiles
directly. The Lexar supplement preserves Arch Extra
`grim 1.5.0-2` and `hyprland-protocols 0.8.0-1`. The supplement pins the
package rows and signatures, lock digest, Lexar tag object, source database
and dated cache. It shares the other origin databases with the same factory
selection. For standalone qualification of this stage, pass
`assemble --factory lexar --predecessor FULL_PUBLIC_COMMIT`. Use
`--factory oz5` with an exact public commit to rehearse the oz5 factory lineage. The updater reads this data from the same signed Git checkout and
does not need a second download of the bundle. Review public redistribution
rights and the packed checkout size against the bootstrap's 256 MiB bundle bound
before signing.

The Arch CacheServer URLs share the supplied literal date. CachyOS uses its
historical archive and generic package mirror as caches. Every Server stays
root-owned and local. Public predecessor qualification and availability of
the exact upstream package and signature bytes at those URLs are release
inputs, even when a local fixture verifies database routing.

## Root authorization

Create `/var/lib/bros-fixed-release` with mode 0700 and
`/var/lib/bros-fixed-repos` with mode 0755. Use atomic root-only writes for
`policy.json` and `pending.json` in the state directory (mode 0600).
`policy.json` contains only `minimum_sequence`, a positive integer set
independently of the offered stage and never lowered during recovery.

`pending.json` contains the following fields. The public predecessor
authorization records both the current desktop commit and factory identity.

| Field | Value |
| --- | --- |
| `channel` | `stable` |
| `tag` | Exact expected annotated Git tag (`vYYYY.MM.N` with optional leading zeros in numeric parts) |
| `commit` | Full 40-character lowercase commit ID |
| `sequence` | Root-authorized positive sequence at or above the configured minimum |
| `selected` | Exact selected subset of `nvidia`, `steam`, `welcome`, in the same order as the manifest |
| `pacman_conf_sha256` | SHA-256 of the audited original `/etc/pacman.conf` |
| `predecessor` | Exact current desktop commit for a qualified public predecessor |
| `factory` | Exact oz5 or Lexar installer revision, present together with `predecessor` |
| `recovery` | Opaque, nonempty identifier of the hook's protected recovery record, at most 256 characters |

Create this authorization from root-verified transition identity, host profile
and recovery evidence. A user-controlled version, worktree, tag name or
profile list cannot establish policy. Serialize creation and removal of
`pending.json` with `apply.lock` and leave it in place during invocation and
any same-authorization retry. The legacy handoff retains this authorization
with its journal for discovery and explicit undo.

Qualify the root, boot/ESP, managed desktop and package DB rollback layout in
the hook, including separate mounts. Quiesce scheduled package operations and
mirror/config writers through activation. In particular, an already started
pacman process could have parsed the old configuration before taking its DB
lock. The helper takes the standard pacman DB lock for the transaction and
configuration activation. It currently supports the standard pacman root,
DB, keyring and hook paths. Its effective config check refuses administrator
holds and path overrides for those settings. The old BrOS optional hold
Include is dropped from the active config and retained in the rollback copy.
The Pin ABI checks remain outside this transaction.

## Unprivileged stage

The stage is an absolute directory with no symlinks in its path. The helper
pins it by directory descriptor, copies the following regular files, and
verifies the copied bytes before any package operation.

- `release.bundle` is a self-contained Git bundle exporting the exact
  `refs/tags/<tag>`. The SSH-signed annotated tag points directly at the
  authorized commit. The commit contains `core/update/fixed-release.json` as
  a mode-100644 blob.
- `lock.json` is the exact deterministic oz5 inventory lock.
- `bros-qoopa.pkg.tar.zst` is the qualified x86-64 archive.
- `<origin>.db` is a tar database for each nonempty selected origin.
  Origins are `bros`, `core`, `extra`, `multilib`, and `cachyos`. Use
  gzip or another compression supported by Python tarfile on the target.
  Include `desc` records and optional matching directory entries. The
  package directory uses the full version including epoch.

The signed profile-matrix manifest uses
`bros-fixed-release-transition-v2` and replaces `selected` and `databases`
with `profiles`. This maps eight profile names to database objects. The
`lexar_welcome` object contains separately pinned evidence and maps the four
Welcome selections to their replacement `extra` database pins. After
selecting a profile, the verifier validates the following internal manifest.

| Key | Value |
| --- | --- |
| `format` | `bros-fixed-release-transition-v1` |
| `sequence` | Integer matching the root authorization |
| `revision` | `9dcf7121cc856a8026316c720321422d7c28119a` |
| `selected` | Array matching the root authorization |
| `lock` | Object with lowercase hex `sha256` and integer byte `size` |
| `qoopa` | Object with `name`, `version` (including any epoch), `arch`, `sha256`, `size` |
| `databases` | Origin to object with lowercase hex `sha256`, integer byte `size` and string array `cache` |

Frozen databases contain the exact selected, post-transition lock closure,
including the qualified Lexar supplement when selected and excluding stock Noctalia and preserved private packages. Keep original
upstream `desc` metadata, including the embedded `PGPSIG`. The helper
verifies the DB digests, exact identity, sizes, hashes and upstream signature
bytes. The BrOS DB metadata must match the authorized Qoopa archive for
dependency and replacement fields. BrOS has an empty cache list. Arch cache
URLs, if used, all use one literal date. CachyOS may use the two contracted
historical/package endpoints. The local, root-owned generation is the only
`Server`. The freeze does not supply a package fetcher or BrOS repair
command. A normal pacman operation still enforces package OpenPGP signatures.
Only the repo-free libalpm file transaction uses the preverified SSH-authorized
Qoopa archive without OpenPGP.

The helper checks the installed inventory against the signed package set.
The shell migration replaces the Noctalia 5.6.0-1 x86_64 lock entry. The helper uses the
same libalpm transaction for preparation and commit so the solver and package
lock stay in force. The archive can write only the shell footprint and must
carry no install scriptlets, links, special files or elevated file modes.
This first migration disables libalpm hooks and scriptlets for the narrow
transaction, so machine-specific boot hooks cannot run. The qualified
transition must account for desktop integration caches normally maintained by
package hooks. It does not disable hooks for ordinary pacman operations. A
second solver run in a disposable copy of the DB verifies that the exact
frozen databases offer zero system upgrades or replacements after the
transition.

System generations can keep an installed provider for a missing locked
package when its architecture matches, its versioned `provides` meets the
locked version and its `replaces` covers that version. The legacy
`zlib-ng-compat` and `lib32-zlib-ng-compat` packages can use their unversioned
package names with the corresponding versioned 64-bit and 32-bit SONAMEs.
Boot, foundation, graphics driver and shell package identities retain their
existing policy. The solver uses the actual installed and frozen metadata,
and BrOS checks the retained replacements against the projected local DB.
Desktop library replacements also go through the runtime ABI checks.

## Recovery handoff

Apply emits the full before/after and concrete addition/removal JSON on stdout
before writing packages. A final text line reports activation or an already
active no-op. The private `journal.json` is authoritative even if the caller
loses stdout. It includes the root authorization and recovery identifier,
manifest hash, generation name, config and DB digests, and the complete
before/after inventories. `pacman.conf.before` saves the previous config bytes.

| Journal phase | Interpretation |
| --- | --- |
| Absent | The helper has not attempted a package commit |
| `prepared` | A package commit could be pending, partial or complete |
| `packages-applied` | Package inventory matched after commit. Pacman config or generation activation could be partial |
| `active` | Package inventory, published generation, active config and seeded sync DBs matched. An identical pending authorization can check this state and return a no-op |

Before invoking apply, provision a root-only `recovery-plan.json` in the state
directory with exactly `recovery` (the same opaque ID as the authorization),
`snapshot` (the decimal snapshot number, as a string), `uid` (the numeric
UID of the administrator authorized to restore it) and `predecessor` (the
full predecessor commit from the signed policy). The supervisor derives these
fields from the verified update in progress.

The helper checks the protected root Snapper snapshot, tags it
`bros-update=fixed-release` to exclude it from legacy pruning and compares the
shell footprint against it before preparing recovery. The old local/sync DBs
are copied under the protected state directory, so a separately mounted
`/var/lib/pacman` can be recovered even if the snapshot lacks the DB. Keep
state and that backup mounted and available for the entire transition and
undo. The helper reads the original shell bytes from the recorded read-only
snapshot. It replays only the outgoing/incoming package file lists and restores
the local/sync databases and pacman.conf. Scope the first transition to a
qualified layout with boot assets under /boot, /efi and /usr/lib/modules.
Boot evidence also includes readable EFI boot order, boot options and BootNext
when present. Recovery stops on a boot mismatch. The supervisor must exclude
boot-writing hooks and qualify the effective boot entry and any device-specific
locations before authorizing apply.

The root apply entry point attempts recovery on a reported apply error. The
installed recovery helper recognizes these operations through sudo as the
original update UID.

- `discover PREDECESSOR TRANSITION TAG` prints the protected snapshot number
  when the active journal matches both commits and the authenticated stable tag.
- `restore SNAPSHOT PREDECESSOR TRANSITION TAG` restores a discovered
  checkpoint, including on retry after root or desktop recovery was interrupted.
- `restore-pending SNAPSHOT PREDECESSOR` restores the matching checkpoint
  using the snapshot and old commit from a pending desktop update.

Status 3 means no matching checkpoint. Authorization and integrity errors
stop the update. The root supervisor can also recover its own recorded
checkpoint directly after a failed legacy update.
The helper serializes with apply and only adopts a stale lock when its inode
was pinned by the checkpoint, after scanning running processes for libalpm.
An unidentified lock requires administrator diagnosis. Keep package and mirror
writers quiesced through system and desktop recovery.

Recovery retains the authorization and sequence policy. The journal advances
through `restoring` and `restored`. Repeat recovery after an interruption to
resume the same operation and verify the restored files and inventory. Active
undo refuses if the recorded installed DB or active pacman.conf has changed.
The generation directory remains available for diagnosis. The user updater
restores the recorded release pointer and managed desktop files as the user
after root recovery. The legacy protocol-1 controller reinstalls desktop files after a reported
failure. If its process or its host stops, the authenticated root service
checks for a committed legacy desktop record and restores interrupted
package changes. The desktop controller can then complete managed-file
recovery through its ordinary undo path.

The signed migration can report desktop service problems during the legacy
controller's final refresh. The legacy updater must still receive a successful
refresh result so it can save its completion record and let the root service
commit. Its final success line is fixed in the installed legacy updater and
may follow a service warning. Native apply and undo check service readiness
after the transaction commits and before printing their own success lines.

If a desktop attempt ends before the package journal exists, a new legacy
update may reuse the identical authenticated stage with a fresh Snapper
checkpoint. Reauthorization after a package rollback requires an
independently approved supervisor procedure. The package journal blocks
another application.

## Stable desktop updates after the freeze

The first freeze journals the privileged tree projection from its authenticated
Git commit. Every later Stable apply and desktop undo asks the permanently
installed helper to verify a private copy of the selected signed tag and tree.
A same-release check exits early. Unauthenticated Edge and changes that need a
new privileged generation are refused on the frozen machine.

The comparison follows the install hook convention. A top-level component
with `hooks/install-root` is protected, including its templates and helpers.
Core's root hook, branding and Pin inputs are protected separately along with
the verifier and the programs that dispatch privileged operations. Ordinary
desktop components and Core's user configuration can change. Later desktop
releases may drop the first migration's package inputs. Introducing a legacy
package manifest or changing the authenticated transition inputs requires a
supported system transition.

The installed verifier receives
`--authorize-desktop STAGE TAG COMMIT PREVIOUS_CHECKPOINT`. The stage contains
a self-contained bundle of the signed tag and its tree. The previous checkpoint
argument is a number or `-`. Only after authorizing the candidate does the
helper create a read-only Snapper root checkpoint and print its number. It
keeps the three newest protected desktop checkpoints subject to retaining the
last successful number, with a separate marker from the original migration
checkpoint. The controller records the returned number before changing the
desktop. A failed verification or checkpoint leaves the desktop unchanged.

There is no reusable sudo authorization for the desktop install. The
controller clears its sudo timestamp, invokes only the installed verifier
with a non-caching sudo request, and runs the desktop install and refresh with
`setpriv --no-new-privs` and root/package steps disabled. Undo of a desktop
update uses the same verification path. Undo of the first freeze still goes
through the installed package recovery helper. The first production transition
must ship the guard and the journal support together. An older installed
verifier or an active journal missing its tree projection refuses a later
desktop update pending a separately authenticated upgrade of the root runtime.

## Native package retirements

The house stager carries the reviewed retirement list in each signed
generation built from the sealed factory lock. Keep that lock and its
digests intact. The target databases omit the declared packages for
every profile. The same names cannot appear in signed additions or the
restore catalog. Carry retirement declarations forward in later generations.

The authenticated lock supplies the factory versions and architectures.
Pacstrap marked some factory requests explicit, just as pacman does when
someone installs an app. Compare both the install time and reason in the
local database against the sealed image. A changed record, an extra in the
previous journal, or any reinstall after a recorded absence stays with the
owner. A future factory image needs its own inventory and matching records.

Under the package lock, keep every provider of a surviving dependency,
including virtual providers and optional dependencies of extra programs.
Keep active schedulers and selected wallpapers. DKMS installations keep
the matching headers and build tools. If they are missing, the regular
repair path checks the pinned archives before committing. An offline repair
needs the archives in the cache or release. Secure Boot installations with
the NVIDIA hook get the standalone sign-file program before headers leave.

For unmodified Meslo and CJK packages, build the two smaller archives
locally from the installed files. The signed helper pins the entire archive
digest including the license and provider metadata. The new packages are
carried in the journal. Keep the originals if the selected bytes differ.

libalpm checks the final plan and applies one transaction after the snapshot.
Package hooks and scriptlets stay disabled. Review any path outside the
ordinary package directories in fixed_release_alpm.py. For modified Paru
and plocate configuration the updater checkpoints the original, the exact
.pacsave and any supported rotation paths. It verifies the saved bytes
before activation and replays the same paths during recovery. The snapshot
and protected database copy supply undo even without a network connection.
