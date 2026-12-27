# BrOS updates

## Update an installed desktop

The update badge, when available in Top Shelf, means a new BrOS release is available. Open a terminal and type `bro update check` to read what changed, then `bro update` to install it. BrOS verifies the release signature first. If it asks for an administrator password, use the password for your laptop. You don't need an account on the update host. You can turn on daily checks with `bro update auto on`. The check only looks for a release.

If the terminal cannot find `bro`, run `~/.local/bin/bro update check`. If the check says it couldn't look up the update host, test the connection by opening the host in your browser. Complete any Wi-Fi sign-in or try a different network. If BrOS can read the release list but the download stalls, retry on another connection. Save the exact error if it persists.

If BrOS doesn't reach the desktop after an update, start the PC again. The startup menu comes up by itself, or tap **Escape** as the PC starts. Choose **Spare BrOS**, or open **Earlier versions** and pick a day that worked. A plain text menu calls them **Snapshots**.

If the desktop acts up, press **Super+Ctrl+Alt+B** to trigger Bail and turn off effects. Run `bro update undo` to reinstall the preceding BrOS release. It can work offline and asks for your administrator password if needed. For a fixed release, undo also restores the system packages and boot files. If the machine can't boot or undo reports a recovery problem, save the Snapper snapshot number printed during the update.

When you undo, BrOS saves decks and settings the older release can't use, and you ride a deck it has. When you update again, BrOS can bring back your deck and settings. If you choose a different deck on the older release, that deck stays selected. A replacement setting you chose there also takes priority.

If undo stops while installing the older desktop, some files may come from each release. Look for a sign-in warning or run `bro update status`. In Toggles, open **Updates**. If **Current version** says **Undo interrupted**, read the warning under **Last check**. Open a terminal and run `bro update` to finish recovery. Enter your administrator password if asked. Before the system switch, this puts back the desktop you were leaving. If the switch already started, BrOS verifies the system checkpoint before finishing the return. While the system version is unconfirmed, the desktop version alone cannot tell you which packages are installed.

If an update fails and BrOS has already restored your release, `bro update undo` tells you what happened. To try again, run `bro update`. To go back one release further, use the exact name BrOS shows, for example `bro go back to v2026.12.4`. In Toggles, **Undo last update** can also offer that older release. Confirm only if you want to go back to the version shown. BrOS keeps only one release to go back to.

### How an update finishes

BrOS works out what each update needs from what changes on that PC. The highest answer wins, also for someone who skipped releases. What an earlier update still needs counts too, in the offer and at the end.

| Answer | What it covers |
|---|---|
| No restart needed | Apps, Studio, Decks, the bar, and other parts that BrOS puts in place while you work. |
| Soft Reset | The desktop, the compositor, the sign-in screen, services and shared libraries. |
| Full restart | The kernel, drivers, firmware, the startup menu and splash, the early-start image, kernel settings, systemd itself, going back to an earlier release, and anything BrOS does not know. |

The offer says it first ("Finishes with a Soft Reset"), and the finished update repeats it with a button in Studio, a notification, or a sentence in the terminal. It stays until that start has happened. Say `bro do I need to restart` at any time. A PC that signs in without a password cannot Soft Reset, so it hears "Restart" instead.

The rules are in `core/update/finish.json`, and `core/lib/finish_update.py` holds the words. A new top-level folder needs a row there, or every update that touches it asks for a full restart. A test names a folder without one. To see what a release will say on a PC that has the release before it, name both commits:

```bash
python3 -IB core/lib/finish_update.py between "$PWD" v2026.12.4 HEAD
```

An update from 12.5 or earlier is run by that release, which cannot say this beforehand. The new release adds the line at the end of it.

### The update notes

People read the notes while BrOS updates. They come with the signed release and are shown as written, newest release first, with the releases somebody skipped below.

| Moment | Studio (Toggles → Updates) | Terminal |
|---|---|---|
| Offer | The notes fill the page, with Install and how the update finishes beside them. | `bro update check` prints them. |
| Installing | The notes stay. The step and the minutes so far are beside them. | `bro update` shows the first page before it asks for the password. Space turns the page. One line under it says how far the update is. |
| Done | The page keeps its place. The finish line and its button appear beside it. | The page stays. The last line says how to finish. |
| After that restart | The page goes back to the settings. | `bro what's new` prints the notes at any time. |

Notes with two headings or more get a TL;DR in Studio: every heading in order, each with its short line if the author wrote one. Clicking a heading scrolls the notes to it, and the one being read is marked. It sits beside the notes and stays there. In a narrow window it is a row of headings above them. With less motion, the notes jump instead of glide. `studio/ui/UpdateNotes.qml` and `UpdateTldr.qml` draw it.

### Find a change from an earlier release

Open **Toggles → Updates → Release history**. Search for a topic or a command,
then open a release. In a narrow window, look for **History**.
Press **F3** for the next match or **Shift+F3** for the
previous one. You can also press **Super+G** and type `bros: Halfpipe`.
Type just `bros:` to browse all the releases. The notes work offline.

| To find out | Say or type |
| --- | --- |
| Which releases have notes on this PC | `bro show release history` |
| Which releases mention Wi-Fi | `bro search release notes for wifi` |
| What came with a particular release | `bro what changed in 2026.12.6` |
| What came after a release, up to the one on this PC | `bro what changed since 2026.12.4` |
| What came after 2026.12.4 through 2026.12.6, newest first | `bro what changed between 2026.12.4 and 2026.12.6` |
| What the last update brought to this PC | `bro what changed since my last update` |
| What changed for Halfpipe in that update | `bro what changed for Halfpipe since my last update` |
| What changed for Little Bro after 12.4 | `bro what changed for Little Bro since 2026.12.4` |

A topic search with **since** shows one matching passage per release, newest
first. It starts after the version you name and stops at the version on this PC.

For the latest update, choose **Read the notes** in Toggles → Updates or say
`bro open the release notes`. To read them in a terminal, use `bro whats new`.
If you jumped from 12.4 to 12.7, you’ll see 12.7, 12.6 and 12.5, newest first.
On a fresh install or after Undo, BrOS may have no previous update to compare.
You can still search the archive or give a release number.

### During an update

The updater keeps the notes in `updates/reading.json` in the BrOS state folder. It writes them at the check, and again before an install starts, also from a drive and without a connection. In a terminal, everything the installer prints goes to `updates/update.log`, and a failed update names that file. Output that is not a terminal, such as a pipe, stays complete.

An update from 12.5 or earlier runs that release's own page and terminal, so the notes lead from the second update on.

To write them, see [What's new](../core/whats-new/README.md).

### Update from a drive

On Stable, put the signed `BrOS-vYYYY.M.P.bundle` at the top level of the USB drive.
Open the drive in Files to mount it, then run `bro update`. BrOS verifies the newest
bundle with the same release key it uses online. If verification fails, BrOS stops
and tells you why. Eject the drive to return to online updates.

### Updates that need an intermediate release

New releases update from v2026.12.4 or newer. On anything older, run
`bro update --to v2026.12.4` first, then `bro update`.

BrOS can install a required intermediate release and continue to your
requested release in one update. The updater verifies the entire signed
route and asks you to confirm it once. The system may still ask for your
administrator password at each protected step. On a drive, put the signed
bundle for each named release beside the final bundle. BrOS will tell you
which bundle is missing before installing anything.

If a route stops between releases, run `bro update` again to continue
without another confirmation. If a release was interrupted mid-install,
follow the updater's recovery message first. `bro update undo` cancels
remaining steps and restores one release at a time. Each step has its own
system checkpoint.

Show Off travels in the signed desktop bundle. `bro update undo` works the same way after an update from a drive.

## For release maintainers

### Set up the first release

1. Start with a reviewed public checkout and a clean baseline. Follow `docs/PUBLISHING.md` in the private repository. Create the public Git account and an empty repo. Use its anonymous HTTPS clone URL as the single update source. Set a separate authenticated push URL if needed.
2. Run `bin/bro ship keygen` in that checkout. SSH asks for a passphrase. The private key lives under `${XDG_STATE_HOME:-$HOME/.local/state}/hyprbro/updates/signing/`. Back it up offline. Commit only `core/update/allowed_signers`, the public trust file. Match the key fingerprint on the USB to your original with `ssh-keygen -lf <key.pub>`. Treat this signing key and the firmware signing keys as separate things.
3. Build the stick using the committed, vetted baseline. Its bundle and initial installed release must represent the same commit. For an installer with a known source, pass `--update-source "$public_https_clone_url"` to `bro install`. Otherwise use `bro set the update source to "$public_https_clone_url"` on first login. `bro about` reports the channel and source. If this baseline predates the committed signers file, give the recipient your public key independently and use `bro update trust <key.pub>`. Changing the URL does not change an established trust anchor. If the anchor file is lost after an update, re-enroll the key from your verified copy.

### Cut and test a release

For public Stable, follow `docs/PUBLISHING.md` in the private repository.

1. Compose one clean public commit on the previous signed release. Include the
   new `VERSION`, the exact reviewed notes under `core/whats-new/releases/`
   and the matching package pins. Keep older notes, commits and tags available.
2. In that publisher, run `bin/bro ship release --plan "$plan" --assets "$assets"`.
   Check the download sizes and the full bundle. Run
   `bin/bro ship test --release-checks "$checks"` with the pinned build inputs.
3. Rehearse the upgrade from supported installations, including a skipped release.
   Check sign-in, recovery from an interruption, Undo and reapplication.
   Record the accepted commit, tree, parent, notes digest and release checks.
4. Use `bin/bro ship release` with the qualification receipt, assets and one-use
   signing file. Wait for anonymous verification of the tag, tree and downloads.
   If interrupted, inspect the saved phase and use `--resume` with the same inputs.
5. Verify the published update on a fresh copy of each supported installation.
   Restart, sign in and check `bro about` and `bro doctor`. Compare the actual
   desktop and system versions and the notes with the approved release.

For an isolated rehearsal of the local updater and release suites, run

```bash
tools/testguard run bash core/test/run.sh update release
```

Stable is the default. It selects the newest eligible numbered tag, verifies that the signed tag name matches the advertised name and signed tree's `VERSION`, and rejects unsigned or unknown signers. A bad newest tag fails closed. `bro update --to TAG` explicitly selects a signed release and may downgrade. `bro use the edge update channel` uses the committed HEAD of `~/.local/src/hyprbro` (or `HYPRBRO_REPO`). Edge installs the registered desktop components offline with `--adopt` and takes a Snapper snapshot. It leaves system packages, pacman configuration, and the checkout in place. Commit or put aside changes to install files before applying. `bro update status` compares the running commit with the checkout and the public Stable tag when the local Git history supports it. `bro update undo` restores the preceding desktop release. Run `bro use the stable update channel` to resume signed updates.

### Prepare an update drive

From the reviewed publishing checkout at the signed release commit, package its tag in a self-contained Git bundle with one ref:

```bash
tag=$(git describe --exact-match --match 'v[0-9]*' HEAD)
git bundle create --version=2 "/path/to/mounted/drive/BrOS-${tag}.bundle" "refs/tags/$tag"
```

Use a full checkout with the tag's history (not a shallow clone). An installed BrOS accepts a drive bundle of up to 4,294,967,295 bytes, and the online update's one-commit pack of the same size; it needs free space on the computer of about twice the bundle plus a safety margin, and says so plainly if it is short. `core/test/test_update_drive_bundle.py` builds this bundle with the command above on every release check. Copy it to the top level of a mounted removable block volume. Any required package artifacts must be in the release itself for installation without a connection. Two distinct signed tags for the same newest version are a conflict. Keep only the intended release on the mounted drives.

### Fixed releases

Run `bro update` once. BrOS selects the newest supported release, takes a recovery checkpoint, and shows its progress as it updates the system and sets up new default components. An earlier installation can skip intervening releases. Use your laptop's administrator password if BrOS asks for it.

A fixed release includes a signed package list and system installer. BrOS verifies the signed release from its own protected copy before running that installer. The original stick updater starts the handoff with administrator access. The handoff verifies the release before it runs any new system hook or changes packages.

BrOS keeps compatible packages that are newer than the release. If the desktop needs a locked version, the update puts that package and any required dependencies back together. The update stops before changes if Pacman cannot prepare a consistent transaction or if it would need to downgrade a protected system package.

With Flatpak installed, you can add an app to your account while keeping the native package set locked. Add Flathub once, then install apps using their Flathub app IDs.

```bash
flatpak remote-add --user --if-not-exists flathub https://flathub.org/repo/flathub.flatpakrepo
flatpak install --user flathub APP_ID
```

Run `bro update undo` to restore the previous desktop, packages, system files and boot files together. It says how long that takes before it starts. An update keeps the programs this PC compiled for the release you're leaving, so undo copies them. If one is missing or has changed, undo compiles it, which takes longer. If the power goes out along the way, start the PC and sign in. BrOS finishes the return by itself. You can apply the same release or a newer one afterward. Your documents and Steam library stay in place.

The update record (`~/.local/state/hyprbro/updates/releases.json`) keeps one release to go back to, so it stays the same size however many updates run, and a second `bro update undo` in a row refuses.

Undo restores the saved boot files byte for byte before you restart.

If you start a restore point from before an update, or BrOS goes back to one by itself, the desktop goes to the same release as the system. When you restart into the newer version, it comes along again. If you choose **Keep this copy**, you're on the older release and `bro update` offers the newer one.

### Releases before fixed updates

A desktop-only update restores its previous desktop files and hooks on undo. Pre-freeze package batches use the earlier package mechanism described below. Their package recovery point is the root snapshot recorded during apply.

### Snapshot retention

BrOS keeps three routine root checkpoints from its own updates. It protects the current transaction, the latest successful recovery point and the latest package recovery points, along with any active, default or manually pinned snapshot. A protected point may stay beyond the routine count. Older checkpoints created by the original updater are included when they still have the original BrOS description and unmodified Snapper metadata.

When root space falls below the reserve, BrOS tries to reclaim space from older eligible snapshots before and after an update. The reserve is 5% of root storage, between 2 and 10 GiB. Measured free space decides when it stops. Btrfs allocates snapshot space as filesystem data changes, so the snapshot count by itself cannot guarantee a byte limit. If the protected snapshots leave too little free space, BrOS reports it. Snapper and Limine keep handling their normal snapshot and boot-menu jobs.

BrOS takes its root checkpoint before the package transaction. It suppresses the redundant Snap-pac pair for that transaction when Snap-pac only covers root. A separately configured home or data snapshot policy keeps running normally. Keep a BrOS checkpoint long-term by marking it important with Snapper.

### Pre-freeze package batches on Stable

A signed release can declare a batch of Pacman packages in `core/update/system-packages.json`. Stable shows the package names and versions when you check for an update. On apply, it verifies the manifest through the existing release key, fetches the files without administrator access, and checks their sizes and SHA-256 hashes. After authorizing and taking the root snapshot, it copies the batch into a private directory and verifies the detached OpenPGP signatures again. Pacman uses the release's package certificate for that transaction. The machine's normal package trust and repositories keep their existing configuration.

Publish only a dependency-compatible batch for the supported installation. Include any missing dependencies as signed archives in the same manifest. Pacman resolves dependencies against the installed database and the signed batch. A missing dependency, a version downgrade, or a package held by Pacman policy stops installation. A package-only retry can complete delivery when the desktop tag is already installed. Retain the package declarations in later applicable releases so systems that skip a tag still receive the package versions.

Hyprland and the ABI packages in `core/pin/versions.lock`, boot artifacts, and kernel modules require a coordinated system upgrade and boot qualification. A Stable package batch is for compatible additions and upgrades such as the BrOS Noctalia build. The user's timer checks availability. Installation still requires running `bro update` and authorizing it.

If the system package step starts and the release later fails, BrOS tries to restore the prior desktop when its prerequisites still hold. The recorded Snapper root snapshot is the system rollback point. `bro update undo` operates on the desktop release and requires compatible installed system packages.

### Prepare a pre-freeze package batch

1. Build and qualify the exact archives for the installed edition. Sign each `.pkg.tar.zst` with an approved OpenPGP package key and keep its adjacent `.sig`. Export the matching public certificate and place it in `core/update/packages/`.
2. Put small archives and signatures directly in that directory, or publish the bytes to anonymous HTTPS asset storage. A signed Git manifest can authenticate either source. Generate the manifest from the signed archives, for example:

   ```bash
   python3 -IB core/tools/package-manifest.py \
     --certificate core/update/packages/release.asc \
     --fingerprint "$package_signer_fingerprint" \
     core/update/packages/*.pkg.tar.zst > core/update/system-packages.json
   ```

   For hosted files, pass `--asset-base HTTPS_URL` and the local paths of the matching archives. Upload both the archives and signatures and verify anonymous HTTPS retrieval before publishing the tag.
3. Commit the manifest and its Git-hosted files, test upgrading from a supported field release, then cut and push the signed BrOS release. The SSH release signature authenticates the manifest and the package signer fingerprint. The separate OpenPGP signatures authenticate the archives for Pacman. Systems with the older updater can install the desktop first and run `bro update` again to complete its package step. Fixed releases use the one-command flow described above.

### Checks and release keys

`bro update auto on|off` controls the opt-in notification timer. It checks stable at most once per 24 hours and skips connections NetworkManager marks metered. `bro update status --json` exposes the cached result for Top Shelf. The timer never installs packages or releases. A timer result is informational. Apply checks the requested release again.

To rotate a key, generate a replacement outside the tree and make a new allowed-signers file. Distribute the replacement public key and its fingerprint to existing users over a channel they already trust. Have them verify the fingerprint, keep a backup of `${XDG_CONFIG_HOME:-$HOME/.config}/hyprbro/updates/allowed_signers`, then replace that file with the new verified key using `bro update trust <key.pub>` once the old file is moved aside. Publish a new signed release and rebuild the stick with the new public key. For a lost key, the same manual re-enrollment is required. For compromise, stop shipping, notify users through an independent channel, remove the old key from all trust files and have users verify a clean baseline before applying again.
