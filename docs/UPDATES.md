# BrOS updates

## For Oz

The update badge, when available in Top Shelf, means Mike has a new BrOS release. Open a terminal and type `bro update check` to read what changed, then `bro update` to install it. BrOS verifies Mike's signature first. If it asks for an administrator password, use the password for your laptop. You don't need an account on the update host. You can turn on daily checks with `bro update auto on`. The check only looks for a release.

If the terminal cannot find `bro`, run `~/.local/bin/bro update check`. If the check says it couldn't look up the update host, test the connection by opening the host in your browser. Complete any Wi-Fi sign-in or try a different network. If BrOS can read the release list but the download stalls, retry on another connection. Send Mike the exact error if it persists.

If the desktop acts up, press **Super+Ctrl+Alt+B** to trigger Bail and turn off effects. Run `bro update undo` to reinstall the preceding BrOS release. It can work offline and asks for your administrator password if needed. It leaves your personal files and system packages alone. If the machine can't boot or undo reports a recovery problem, give Mike the Snapper snapshot number printed during the update.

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

### System upgrades and Pin

`bro update` does not run Pacman transactions. The signed release's `core/pin/versions.lock` must declare the exact installed upstream Hyprland version, ignoring the distribution package release suffix. Other declared package prerequisites for installed components must already be present. Pin still gates plugins by runtime version and ABI. An administrator can explicitly enable `bro pin hold` to hold the Hyprland ABI package set through Pacman, and inspect it with `bro pin status`. Check the effect before enabling the hold on an adopted system. Holding packages can make a rolling system upgrade fail dependency resolution. Ask Mike for a coordinated full-system upgrade when that happens.

A future combined BrOS/system upgrade should validate the proposed Pacman transaction against the signed candidate, use a full distribution upgrade, coordinate the Pin hold and the boot signer, reboot for a changed running ABI as required, and preserve a tested system rollback point. The current updater does not perform that combined transaction or silently change Pin settings.

### Checks and release keys

`bro update auto on|off` controls the opt-in notification timer. It checks stable at most once per 24 hours and skips connections NetworkManager marks metered. `bro update status --json` exposes the cached result for Top Shelf. The timer never installs packages or releases. A timer result is informational. Apply checks the requested release again.

To rotate a key, generate a replacement outside the tree and make a new allowed-signers file. Distribute the replacement public key and its fingerprint to existing users over a channel they already trust. Have them verify the fingerprint, keep a backup of `${XDG_CONFIG_HOME:-$HOME/.config}/hyprbro/updates/allowed_signers`, then replace that file with the new verified key using `bro update trust <key.pub>` once the old file is moved aside. Publish a new signed release and rebuild the stick with the new public key. For a lost key, the same manual re-enrollment is required. For compromise, stop shipping, notify users through an independent channel, remove the old key from all trust files and have users verify a clean baseline before applying again.
