#!/usr/bin/env python3
"""Exercise the actual libalpm solver without a host package call or a download."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md
import ctypes as C
import io
import os
from pathlib import Path
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "apps/lib"), str(ROOT / "core/lib")]
from fixed_release_alpm import Link, P, Transaction, linked
import system_packages
from system_packages import AppTransaction


def add_member(tar, name, content):
    data = content.encode()
    member = tarfile.TarInfo(name)
    member.mode = 0o644
    member.size = len(data)
    tar.addfile(member, io.BytesIO(data))


def main():
    # A configured repository or a forged installer request cannot reach a transaction in this build.
    def forbidden(*args, **kwargs):
        raise AssertionError("The dormant native helper reached a package transaction.")

    system_packages.snapshot = forbidden
    system_packages.mutate = forbidden
    for action in ("find", "add", "remove", "list"):
        assert system_packages.main(action, "sample-lib") == 4
    with tempfile.TemporaryDirectory(prefix="app-solver-", dir=os.environ["APPS_TEST_SCRATCH"]) as work:
        root = Path(work)
        database = root / "db"
        (database / "sync").mkdir(parents=True)
        log = root / "pacman.log"
        local_archive = root / "local.pkg.tar"
        with tarfile.open(local_archive, "w") as archive:
            add_member(archive, ".PKGINFO", "pkgname = sample-lib\npkgver = 1-1\narch = any\nsize = 10\n")
            add_member(archive, "usr/lib/sample-lib", "initial")
        with Transaction(root, database, log, db_only=True) as seed:
            pkg = P()
            seed.checked(seed.pkg_load, bytes(local_archive), 1, 0, C.byref(pkg))
            seed.checked(seed.add_pkg, pkg)
            seed.checked(seed.trans_prepare, C.byref(Link()))
            seed.apply()
        assert not (root / "usr").exists()
        repo = "bros-apps-test"
        with tarfile.open(database / "sync" / f"{repo}.db", "w:gz") as archive:
            for name, version, need in (("sample-lib", "2-1", ""), ("incompatible", "1-1", "sample-lib>=2"),
                                         ("compatible", "1-1", "sample-lib>=1")):
                fields = {"NAME": name, "VERSION": version, "ARCH": "any", "FILENAME": f"{name}.pkg.tar",
                          "DESC": "Solver fixture"}
                if need:
                    fields["DEPENDS"] = need
                text = "\n".join(f"%{key}%\n{value}\n" for key, value in fields.items())
                add_member(archive, f"{name}-{version}/desc", text)
        for name, allowed in (("incompatible", False), ("compatible", True)):
            with AppTransaction(database, root=root, log=log, cache=root, repos={repo: root.as_uri()}) as tx:
                assert (database / "db.lck").exists()
                local = tx.get_localdb(tx.handle)
                target = tx.candidate(tx.sources, name)
                assert target
                assert tx.plan(name, target, local, removing=False) == allowed
                additions = {tx.pkg_get_name(pkg) for pkg in linked(tx.trans_get_add(tx.handle))}
                assert (b"sample-lib" in additions) != allowed
            assert not (database / "db.lck").exists()
        with AppTransaction(database, root=root, log=log, cache=root) as tx:
            assert {row["name"]: row["version"] for row in tx.installed()} == {"sample-lib": "1-1"}
        print("Native solver: allowed a new package and refused a dependency upgrade under db.lck.")


if __name__ == "__main__":
    main()
