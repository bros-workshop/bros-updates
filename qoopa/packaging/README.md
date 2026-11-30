# BrOS Qoopa packaging

`bros-qoopa` replaces `noctalia` and provides its full package version.
The shell still runs as `noctalia` and reads configuration and state under
the existing `noctalia` XDG paths. It retains the original D-Bus and IPC
names, desktop IDs, service name, assets path, plugin API, and PAM helper.

## Build

Stage the committed source in a new directory. Use a Git version with
`git archive --mtime` support. The recipe checks the staged archive digest.

```bash
qoopa/packaging/stage-source.sh RELEASE_COMMIT /absolute/scratch/qoopa-build
```

Copy that directory into an isolated generic Arch x86-64 builder with
`base-devel` and the runtime and build dependencies from `PKGBUILD`.
Run as an unprivileged build user. For a repeat of a prior build, use its
recorded package inputs, makepkg configuration, and `SOURCE_DATE_EPOCH`.

```bash
cd /build
makepkg --verifysource
nice -n 10 makepkg --cleanbuild --log
sha256sum bros-qoopa-*.pkg.tar.zst
```

To update the source pin after a source change, commit the change, stage it
in an empty directory, then update the recipe with the reported SHA-256.
Stage the release revision again and run `makepkg --verifysource`.

## Qualify

From the isolated environment, compare the package against the pinned Arch
`noctalia 5.6.0-1` package, then run the migration and native contract
checks. The migration test needs a disposable root with the stock package
installed. Create `/run/qoopa-disposable-test-root` inside that guest for
the test. The native fixture needs Sway, software EGL, D-Bus, and jq. Run it
as a regular user after the migration.

```bash
./tests/package-interface.sh STOCK_PKG QOOPA_PKG /absolute/scratch/interfaces
./tests/migrate.sh QOOPA_PKG /absolute/scratch/migration
./tests/shell-contracts.sh /tmp/qoopa-contracts
python3 -B ../installer/factory/noctalia/check-cues.py ../qoopa --boombox-source ../boombox
```

Run the last command from `qoopa/` in an isolated build environment
with a disposable home and temporary directory. Inspect the linked binaries
on a baseline CPU as a separate release check. The underlying contracts
are documented in the [factory README](../../installer/factory/noctalia/README.md).
