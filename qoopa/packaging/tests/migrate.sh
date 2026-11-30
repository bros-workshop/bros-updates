#!/usr/bin/env bash
# Run only as root inside a disposable Arch guest with stock noctalia installed.
set -euo pipefail
candidate=$(realpath -- "${1:?Qoopa package required}")
scratch=$(realpath -- "${2:?New disposable output directory required}")
if [[ $EUID != 0 || ! -f /run/qoopa-disposable-test-root ]]; then
  printf 'This test requires a disposable Arch root marked by /run/qoopa-disposable-test-root\n' >&2
  exit 2
fi
mkdir -- "$scratch"

cat > "$scratch/pacman.conf" <<'CONF'
[options]
Architecture = x86_64
LocalFileSigLevel = Never
CONF
pacman_test() {
  pacman --config "$scratch/pacman.conf" "$@"
}

[[ $(pacman_test -Q noctalia) == 'noctalia 5.6.0-1' ]]
if pacman_test -Qq | grep -Fx bros-qoopa; then exit 1; fi
[[ $(pacman_test -Qp "$candidate") == 'bros-qoopa 5.6.0-1.5' ]]

mkdir "$scratch/consumer"
cat > "$scratch/consumer/.PKGINFO" <<'PKGINFO'
pkgname = qoopa-dependency-fixture
pkgver = 1-1
pkgdesc = Versioned Noctalia dependency fixture
size = 0
arch = any
depend = noctalia>=5.6.0-1
PKGINFO
consumer="$scratch/qoopa-dependency-fixture-1-1-any.pkg.tar.zst"
bsdtar --zstd -cf "$consumer" -C "$scratch/consumer" .PKGINFO
pacman_test -U --noconfirm "$consumer"

# Local transactions use the conflict question, not the sync replacement rule.
# 4 is ALPM_QUESTION_CONFLICT_PKG. The only installed conflict is stock noctalia.
pacman_test -U --noconfirm --ask 4 "$candidate"
if pacman_test -Qq | grep -Fx noctalia; then exit 1; fi
pacman_test -Q bros-qoopa qoopa-dependency-fixture
pacman_test -T 'noctalia>=5.6.0-1'
pacman_test -T 'noctalia>=5.6.0-1.4'
pacman_test -Qo /usr/bin/noctalia /usr/lib/noctalia/noctalia-pam-helper

# Resolve a new package depending on noctalia with only the provider installed.
pacman_test -R --noconfirm qoopa-dependency-fixture
pacman_test -U --noconfirm "$consumer"
pacman_test -Q qoopa-dependency-fixture

# Query a repo with only the versioned provider available on a fresh dependency install.
pacman_test -R --noconfirm qoopa-dependency-fixture bros-qoopa
mkdir "$scratch/repo"
candidate_name=${candidate##*/}
consumer_name=${consumer##*/}
ln "$candidate" "$scratch/repo/$candidate_name"
ln "$consumer" "$scratch/repo/$consumer_name"
repo-add "$scratch/repo/qoopa-fixture.db.tar.gz" \
  "$scratch/repo/$candidate_name" "$scratch/repo/$consumer_name"
cat >> "$scratch/pacman.conf" <<CONF

[qoopa-fixture]
SigLevel = Never
Server = file://$scratch/repo
CONF
pacman_test -Sy --noconfirm qoopa-dependency-fixture
pacman_test -Q bros-qoopa qoopa-dependency-fixture
if pacman_test -Qq | grep -Fx noctalia; then exit 1; fi
