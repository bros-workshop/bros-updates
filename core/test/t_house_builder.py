"""core/tools/make-house-builder.py over three tiny fake packages in a temp dir."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import hashlib
import io
import json
import os
import random
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / "tools" / "make-house-builder.py"
PINS = TOOL.parent / "builder-pins"
EPOCH = "1796526483"
failures = 0
checks = 0


def check(condition, label):
    global failures, checks
    checks += 1
    if not condition:
        failures += 1
        print("FAIL:", label)


def package(directory, filename, name, depends=(), provides=(), arch="x86_64", files=None, extra=""):
    info = f"pkgname = {name}\npkgbase = {name}\npkgver = 1.0-1\npkgdesc = fixture\narch = {arch}\nbuilddate = 1\nsize = 3\n"
    info += "".join(f"depend = {d}\n" for d in depends) + "".join(f"provides = {p}\n" for p in provides) + extra
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.GNU_FORMAT) as tar:
        for path, data in {".PKGINFO": info.encode(), **(files or {f"usr/bin/{name}": b"#!/bin/sh\n"})}.items():
            member = tarfile.TarInfo(path)
            member.size, member.mode = len(data), 0o755
            tar.addfile(member, io.BytesIO(data))
        if name == "fixture-tool":
            helper = tarfile.TarInfo("usr/lib/restricted-helper")
            helper.mode, helper.size = 0o4350, 1
            tar.addfile(helper, io.BytesIO(b"x"))
            alias = tarfile.TarInfo("usr/share/license-link")
            alias.type, alias.linkname = tarfile.SYMTYPE, "/usr/share/licenses"
            tar.addfile(alias)
        link = tarfile.TarInfo(f"usr/share/{name}.lnk")
        link.type, link.linkname = tarfile.SYMTYPE, f"../bin/{name}"
        tar.addfile(link)
    target = Path(directory) / filename
    target.write_bytes(subprocess.run(["/usr/bin/zstd", "-qc"], input=raw.getvalue(), stdout=subprocess.PIPE, check=True).stdout)
    return target


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run(pool, lock, lock_sha, pins, out, *extra, conf=None):
    command = [sys.executable, "-IB", str(TOOL), "--name", "fixture", "--want", "fixture-tool", "--pool", str(pool),
               "--lock", str(lock), "--lock-sha256", lock_sha, "--pins", str(pins), "--out", str(out),
               "--source-date-epoch", EPOCH, *extra]
    if conf:
        command += ["--makepkg-conf", str(conf)]
    return subprocess.run(command, capture_output=True, text=True)


def package_delta():
    """Use the real builder setting, then ask Git for a one-step thin pack."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "bros-demo.pkg.tar.zst"
        git = ["git", "-C", tmp, "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
               "-c", "commit.gpgSign=false"]
        subprocess.run([*git, "init", "-q", "-b", "main"], check=True)
        content = random.Random(42).randbytes(512 * 1024)
        for version in (b"1", b"2"):
            raw = version + content
            encoded = subprocess.check_output(
                ["bash", "-ec", 'source "$1"; "${COMPRESSZST[@]}"', "_", PINS / "makepkg.conf"], input=raw)
            check(subprocess.check_output(["zstd", "-dq"], input=encoded) == raw, "exact package bytes")
            path.write_bytes(encoded)
            subprocess.run([*git, "add", path.name], check=True)
            subprocess.run([*git, "commit", "-qm", "fixture"], check=True)
        delta = subprocess.check_output([*git, "pack-objects", "--stdout", "--thin", "--revs", "-q"],
                                        input=b"HEAD\n^HEAD~1\n")
        check(len(delta) < len(raw) // 10, "a metadata edit transfers only the difference")


def main():
    package_delta()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        pool = tmp / "pool"
        pool.mkdir()
        base = package(pool, "fixture-base-1.0-1-any.pkg.tar.zst", "fixture-base", ["fixture-lib"], arch="any",
                       provides=["base-devel", "pacman", "fakeroot", "zstd", "libarchive", "git", "pkgconf"])
        lib = package(pool, "fixture-lib-1.0-1-x86_64.pkg.tar.zst", "fixture-lib", provides=["libfixture.so=1-64"])
        tool = package(pool, "fixture-tool-1.0-1-x86_64.pkg.tar.zst", "fixture-tool", ["libfixture.so=1-64"])
        lock = tmp / "lock.json"
        lock.write_text(json.dumps({"packages": {sha(lib): {"name": "fixture-lib", "version": "1.0-1", "arch": "x86_64",
                                                           "filename": lib.name, "sha256": sha(lib), "size": 1}}}))
        pins = tmp / "SHA256SUMS"
        pins.write_text(f"{sha(base)}  {base.name}\n{sha(tool)}  {tool.name}\n")
        lock_sha = sha(lock)

        one, two = tmp / "one", tmp / "two"
        first, second = run(pool, lock, lock_sha, pins, one), run(pool, lock, lock_sha, pins, two)
        check(first.returncode == 0 and second.returncode == 0, f"builds succeed: {first.stderr}{second.stderr}")
        archive = one / "fixture-arch-builder.tar.zst"
        check(first.stdout.strip() == sha(archive) == sha(two / archive.name), "same archive hash on two runs")
        receipt = json.loads((one / "builder-receipt.json").read_text())
        check((one / "builder-receipt.json").read_bytes() == (two / "builder-receipt.json").read_bytes(), "same receipt")
        check(receipt["sha256"] == sha(archive) and receipt["makepkg_conf_sha256"] == sha(PINS / "makepkg.conf"), "receipt hashes")
        check({row["name"]: row["origin"] for row in receipt["packages"]} ==
              {"fixture-base": "supplement", "fixture-lib": "lock", "fixture-tool": "supplement"}, "origins")
        raw = subprocess.run(["/usr/bin/zstd", "-dcq", str(archive)], stdout=subprocess.PIPE, check=True).stdout
        with tarfile.open(fileobj=io.BytesIO(raw)) as tar:
            members = tar.getmembers()
            names = [m.name for m in members]
            check(tar.getmember("usr/lib/restricted-helper").mode == 0o4350 and
                  tar.extractfile("usr/lib/restricted-helper").read() == b"x", "preserve unreadable helper mode")
            check(tar.getmember("usr/share/license-link").linkname == "/usr/share/licenses",
                  "absolute license symlink preserved")
            check({"etc/pacman.d/gnupg", "etc/pacman.d/hooks", "var/cache/pacman/pkg", "var/log"} <= set(names),
                  "offline pacman paths exist")
            check(names == sorted(names), "members sorted")
            check({m.mtime for m in members} == {int(EPOCH)} and {(m.uid, m.gid, m.uname, m.gname) for m in members} == {(0, 0, "", "")},
                  "fixed mtime and owners")
            check({"usr/bin/fixture-tool", "usr/bin/fixture-lib", "etc/makepkg.conf", "etc/pacman.conf",
                   "var/lib/pacman/local/fixture-lib-1.0-1/desc", "var/lib/pacman/local/ALPM_DB_VERSION"} <= set(names), "root content")
            check(str(tmp) not in raw.decode("latin-1"), "no host path in archive")

        def refuses(label, directory, pool_dir=pool, lock_path=lock, lock_hash=lock_sha, pin_path=pins, **kw):
            result = run(pool_dir, lock_path, lock_hash, pin_path, directory, **kw)
            check(result.returncode == 1 and "make-house-builder:" in result.stderr and not (directory / "builder-receipt.json").exists(),
                  f"refuses {label}: {result.stderr}")
            return result.stderr

        # A _v4 file.
        v4pool = tmp / "v4pool"
        v4pool.mkdir()
        for path in (base, lib):
            (v4pool / path.name).write_bytes(path.read_bytes())
        v4 = package(v4pool, "fixture-tool-1.0-1.1-x86_64_v4.pkg.tar.zst", "fixture-tool", ["libfixture.so=1-64"])
        v4pins = tmp / "v4pins"
        v4pins.write_text(f"{sha(base)}  {base.name}\n{sha(v4)}  {v4.name}\n")
        check("v2/v3/v4" in refuses("a _v4 file name", tmp / "o1", v4pool, pin_path=v4pins), "v4 name message")
        # An arch = x86_64_v4 .PKGINFO under an innocent file name.
        archpool = tmp / "archpool"
        archpool.mkdir()
        for path in (base, lib):
            (archpool / path.name).write_bytes(path.read_bytes())
        sneaky = package(archpool, "fixture-tool-1.0-1-x86_64.pkg.tar.zst", "fixture-tool", ["libfixture.so=1-64"], arch="x86_64_v4")
        arch_pins = tmp / "archpins"
        arch_pins.write_text(f"{sha(base)}  {base.name}\n{sha(sneaky)}  {sneaky.name}\n")
        check("arch" in refuses("a v4 .PKGINFO arch", tmp / "o2", archpool, pin_path=arch_pins), "v4 arch message")
        # A hash mismatch.
        bad = tmp / "badpins"
        bad.write_text(f"{sha(base)}  {base.name}\n{'0' * 64}  {tool.name}\n")
        check("does not match" in refuses("a hash mismatch", tmp / "o3", pin_path=bad), "mismatch message")
        # An unpinned package.
        loose = tmp / "loosepins"
        loose.write_text(f"{sha(base)}  {base.name}\n")
        check("not pinned" in refuses("an unpinned package", tmp / "o4", pin_path=loose), "unpinned message")
        # A lock that differs from its pin.
        check("lock" in refuses("a changed lock", tmp / "o5", lock_hash="0" * 64).lower(), "lock message")
        # A missing dependency.
        gone = tmp / "gonepool"
        gone.mkdir()
        for path in (base, tool):
            (gone / path.name).write_bytes(path.read_bytes())
        check("Unresolved" in refuses("an unresolved dependency", tmp / "o6", gone), "unresolved message")
        # makepkg.conf with -march=native.
        native = tmp / "makepkg.conf"
        native.write_text((PINS / "makepkg.conf").read_text().replace("-march=x86-64 ", "-march=native "))
        check("march" in refuses("-march=native", tmp / "o7", conf=native), "native message")
        # The pinned configuration passes and the seeded pins are well formed.
        seeded = [line.split()[1] for line in (PINS / "SHA256SUMS").read_text().splitlines()]
        check(len(set(seeded)) == len(seeded) and "hyprland-protocols-0.8.0-1-x86_64.pkg.tar.zst" in seeded and all(n.endswith(("-any.pkg.tar.zst", "-x86_64.pkg.tar.zst")) for n in seeded), "seeded pins are generic")
    print(f"{checks - failures} of {checks} checks passed")
    return 1 if failures else 0


sys.exit(main())
