# BrOS drive preview

The public preview ISO opens **Your drives** on the CachyOS live desktop. It displays drive names, models, sizes and filesystems. Select **Close preview** and shut down the live session when you are finished. To install HyprBro on an existing CachyOS system, follow the [desktop quickstart](../docs/OZ.md).

## Build and verify the preview

Start from a clean public `main` checkout at the signed release tag for the version in `VERSION`. The staging script verifies the tag with the checkout’s release signer and checks that the tag points to `HEAD`.

Set `ISO` to the stock CachyOS 261123 desktop ISO path and `PACKAGES` to the matching `offline-packages.tar` path. Staging verifies both against the [pinned input hashes](test/source.sha256). For offline staging, set `BROS_BUILD_TOOLS_DIR` to a directory containing the [pinned builder packages](test/tools.sha256).

Run these commands from the checkout root on a Linux host with KVM and an x86-64-v4 CPU. The builder starts a disposable guest with 4 GiB of RAM and writes the ISO and its checksum into the empty output directory.

```sh
work=$(mktemp -d "$HOME/bros-preview.XXXXXX")
export TMPDIR="$work/tmp"
mkdir "$TMPDIR" "$work/output"

installer/test/stage.sh "${ISO:?Set ISO to the stock ISO path}" \
  "${PACKAGES:?Set PACKAGES to the matching archive path}" "$work/input"
installer/build.sh "$work/input" "$work/output" --dry-run
installer/test/build-vm.sh "$work/input" "$work/output"
(cd "$work/output" && sha256sum -c BrOS-261123-preview1.iso.sha256)
```

Boot `BrOS-261123-preview1.iso` as optical media in a disposable VM to open the drive preview.
