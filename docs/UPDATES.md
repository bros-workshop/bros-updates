# BrOS updates

## For Oz

The update badge, when available in Top Shelf, means Mike has a new BrOS release. Open a terminal and type `bro update check` to read what changed, then `bro update` to install it. BrOS verifies Mike's signature first. If it asks for an administrator password, use the password for your laptop. You don't need an account on the update host. You can turn on daily checks with `bro update auto on`. The check only looks for a release.

If the terminal cannot find `bro`, run `~/.local/bin/bro update check`. If the check says it couldn't look up the update host, test the connection by opening the host in your browser. Complete any Wi-Fi sign-in or try a different network. If BrOS can read the release list but the download stalls, retry on another connection. Send Mike the exact error if it persists.

If the desktop acts up, press **Super+Ctrl+Alt+B** to trigger Bail and turn off effects. Run `bro update undo` to reinstall the preceding BrOS release. It can work offline and asks for your administrator password if needed. Desktop undo leaves your personal files and system packages alone. If an update included system packages, the snapshot is the system rollback point. If the machine can't boot or undo reports a recovery problem, give Mike the Snapper snapshot number printed during the update.

## For Mike

### Set up the first release

1. Start with a reviewed public checkout and a clean baseline. Review the source and license inventories. Create the public Git account and an empty repo. Use its anonymous HTTPS clone URL as the single update source. Set a separate authenticated push URL if needed.
2. Run `bin/bro ship keygen` in that checkout. SSH asks for a passphrase. The private key lives under `${XDG_STATE_HOME:-$HOME/.local/state}/hyprbro/updates/signing/`. Back it up offline. Commit only `core/update/allowed_signers`, the public trust file. Match the key fingerprint on the USB to your original with `ssh-keygen -lf <key.pub>`. Treat this signing key and the firmware signing keys as separate things.
3. Build the stick using the committed, vetted baseline. Its bundle and initial installed release must represent the same commit. For an installer with a known source, pass `--update-source "$public_https_clone_url"` to `bro install`. Otherwise use `bro update set-source "$public_https_clone_url"` on first login. `bro about` reports the channel and source. If this baseline predates the committed signers file, give the recipient your public key independently and use `bro update trust <key.pub>`. Changing the URL does not change an established trust anchor. If the anchor file is lost after an update, re-enroll the key from your verified copy.

### Cut and test a release

1. Update `VERSION` to the next number, such as `2026.11.1 Full Send`, and commit it with the code. The tag will be `v2026.11.1`. The installer uses the number from `VERSION` for `BROS_VERSION` when BrOS branding is enabled. Maintain the tested Hyprland version in `core/pin/versions.lock` and keep the broader runtime plugin allowlist accurate.
2. Write a short first line and a few plain-language notes in a file outside the checkout. Run `bin/bro ship --local --notes "$notes"` on your publishing branch. It requires a clean tree, checks that the version advances beyond existing local release tags, runs the core suites and Lingo check in isolated homes, then creates a signed annotated tag at the tested commit. Without a notes file, it derives notes from commit subjects since the previous reachable release tag. Review that output before publishing. Confirm the component builds, any updated root hooks and the changes themselves have been qualified on the supported edition.
3. To rehearse without a host, run the local-bare-repository updater suite shown below. Use another checkout and an update-capable test installation to dogfood. After publishing, use `bro update check` and `bro update --to v2026.11.1` there before telling Oz to apply. Check `bro about` and `bro doctor` after loading the desktop, try `bro update undo`, and reinstall the candidate. Exercise boot and snapshot recovery on each edition you plan to support. Keep your publishing checkout on its branch.
4. Set the publisher's public fetch URL with `bin/bro update set-source "$public_https_clone_url"`. With the remote named `public`, run `bin/bro ship --push public` to publish the tag you already cut. It verifies the tag at HEAD and pushes the branch and exact tag together. The host must support atomic pushes. For a one-command cut and push after normal qualification, use `bin/bro ship public --notes "$notes"`. Keep earlier public release commits and tags reachable so existing installations can negotiate from their signed base and download only missing objects.

```bash
test_home=$(mktemp -d)
env -i HOME="$test_home" PATH=/usr/bin:/bin LC_ALL=C.UTF-8 HYPRBRO_NO_LIVE=1 \
  bash core/test/run.sh update release
```

Stable is the default. It selects the newest eligible numbered tag, verifies that the signed tag name matches the advertised name and signed tree's `VERSION`, and rejects unsigned or unknown signers. A bad newest tag fails closed. `bro update --to TAG` explicitly selects a signed release and may downgrade. `bro update channel edge` opts into the HTTPS host's default branch tip without signature verification for development machines. Switch back with `bro update channel stable` and select a signed version when returning from edge. Keep personal edits out of the managed checkout. A dirty checkout or a mismatch with the current release stops apply before the desktop changes. Continue using `bro dev` from a development checkout.

### What apply and undo cover

The updater fetches into a temporary Git repository and verifies the release before importing it. When the host advertises the installed release's signed tag, the updater uses that commit as its download base. If the advertised release is already installed, verification uses the existing Git objects. The updater checks the installed package prerequisites and stages an immutable-by-convention archive using the `bro release` layout. Before changing the installed desktop, it asks once for administrator authorization and saves a Snapper `root` snapshot. It preserves the installed component selection and adopt choice, runs the existing install hooks from the staged archive, and atomically switches `release/current` after success. A reported failure triggers recovery using the previous release, including reinstalling its hooks and removing newly tracked managed files. An interrupted transaction is recorded. Run `bro update undo` to retry recovery. Core batches its fragment reloads. Individual component and root hooks still write their own files during install, so this is recovery through reinstall, with a separate system snapshot for failures beyond the installer. Keep the most recent known-good boot entry.

On standard Limine installs the configured Snapper root snapshot and existing Limine snapshot sync handle the boot-menu side. The updater uses Snapper and does not write its own boot-menu entries. The Secure Boot pilot also uses Limine with signed artifacts and its own re-signing hooks. This updater has not qualified cold-boot recovery with those hooks. A future systemd-boot setup can use a Snapper root snapshot for system recovery if configured, but needs a separate tested boot-entry and signed-artifact recovery flow. Apply refuses to proceed if Snapper fails. Undo itself changes the checkout and reinstalls BrOS files. It never rolls back Pacman packages, home subvolumes, firmware, or the ESP. Recovery for those is a separate system operation.

### Getting the package-capable updater

An existing installation with signed Stable updates can install the newer updater over its current HTTPS source. If the first release includes the updater and system packages together, the older client installs the desktop on the first `bro update`. Run `bro update` again on the new client to apply the package step. Subsequent compatible package releases can apply in one pass.

### Snapshot retention

BrOS keeps three routine root checkpoints from its own updates. It protects the current transaction, the latest successful recovery point and the latest package recovery points, along with any active, default or manually pinned snapshot. A protected point may stay beyond the routine count. Older checkpoints created by the original updater are included when they still have the original BrOS description and unmodified Snapper metadata.

When root space falls below the reserve, BrOS tries to reclaim space from older eligible snapshots before and after an update. The reserve is 5% of root storage, between 2 and 10 GiB. Measured free space decides when it stops. Btrfs allocates snapshot space as filesystem data changes, so the snapshot count by itself cannot guarantee a byte limit. If the protected snapshots leave too little free space, BrOS reports it. Snapper and Limine keep handling their normal snapshot and boot-menu jobs.

BrOS takes its root checkpoint before the package transaction. It suppresses the redundant Snap-pac pair for that transaction when Snap-pac only covers root. A separately configured home or data snapshot policy keeps running normally. Keep a BrOS checkpoint long-term by marking it important with Snapper.

### System packages on Stable

A signed release can declare a batch of Pacman packages in `core/update/system-packages.json`. Stable shows the package names and versions when you check for an update. On apply, it verifies the manifest through the existing release key, fetches the files without administrator access, and checks their sizes and SHA-256 hashes. After authorizing and taking the root snapshot, it copies the batch into a private directory and verifies the detached OpenPGP signatures again. Pacman uses the release's package certificate for that transaction. The machine's normal package trust and repositories keep their existing configuration.

Publish only a dependency-compatible batch for the supported installation. Include any missing dependencies as signed archives in the same manifest. Pacman resolves dependencies against the installed database and the signed batch. A missing dependency, a version downgrade, or a package held by Pacman policy stops installation. A package-only retry can complete delivery when the desktop tag is already installed. Retain the package declarations in later applicable releases so systems that skip a tag still receive the package versions.

Hyprland and the ABI packages in `core/pin/versions.lock`, boot artifacts, and kernel modules require a coordinated system upgrade and boot qualification. A Stable package batch is for compatible additions and upgrades such as the BrOS Noctalia build. The user's timer checks availability. Installation still requires running `bro update` and authorizing it.

If the system package step starts and the release later fails, BrOS tries to restore the prior desktop when its prerequisites still hold. The recorded Snapper root snapshot is the system rollback point. `bro update undo` operates on the desktop release and requires compatible installed system packages.

### Prepare a release with packages

1. Build and qualify the exact archives for the installed edition. Sign each `.pkg.tar.zst` with an approved OpenPGP package key and keep its adjacent `.sig`. Export the matching public certificate and place it in `core/update/packages/`.
2. Put small archives and signatures directly in that directory, or publish the bytes to anonymous HTTPS asset storage. A signed Git manifest can authenticate either source. Generate the manifest from the signed archives, for example:

   ```bash
   python3 -IB core/tools/package-manifest.py \
     --certificate core/update/packages/release.asc \
     --fingerprint "$package_signer_fingerprint" \
     core/update/packages/*.pkg.tar.zst > core/update/system-packages.json
   ```

   For hosted files, pass `--asset-base HTTPS_URL` and the local paths of the matching archives. Upload both the archives and signatures and verify anonymous HTTPS retrieval before publishing the tag.
3. Commit the manifest and its Git-hosted files, test upgrading from a supported field release, then cut and push the signed BrOS release. The SSH release signature authenticates the manifest and the package signer fingerprint. The separate OpenPGP signatures authenticate the archives for Pacman. Systems with the older updater can install the desktop first and run `bro update` again to complete its package step. A package-capable bootstrap release makes subsequent updates a single application.

### Checks and release keys

`bro update auto on|off` controls the opt-in notification timer. It checks stable at most once per 24 hours and skips connections NetworkManager marks metered. `bro update status --json` exposes the cached result for Top Shelf. The timer never installs packages or releases. A timer result is informational. Apply checks the requested release again.

To rotate a key, generate a replacement outside the tree and make a new allowed-signers file. Distribute the replacement public key and its fingerprint to existing users over a channel they already trust. Have them verify the fingerprint, keep a backup of `${XDG_CONFIG_HOME:-$HOME/.config}/hyprbro/updates/allowed_signers`, then replace that file with the new verified key using `bro update trust <key.pub>` once the old file is moved aside. Publish a new signed release and rebuild the stick with the new public key. For a lost key, the same manual re-enrollment is required. For compromise, stop shipping, notify users through an independent channel, remove the old key from all trust files and have users verify a clean baseline before applying again.
