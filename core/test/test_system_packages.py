"""Use two synthetic Pacman packages on a disposable root inside t_packages.sh."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
sys.path.insert(0, sys.argv[1])
import update_packages as p
base=Path("/tmp/test")
base.mkdir(exist_ok=True)
root=base/'root'
(root/'var/lib/pacman').mkdir(parents=True)
(root/'var/cache/pacman/pkg').mkdir(parents=True)
(root/'etc').mkdir(exist_ok=True)
subprocess.run(["/usr/bin/gpg","--batch","--pinentry-mode","loopback","--passphrase","",
               "--quick-gen-key","BrOS Fixture <fixture@invalid>","ed25519","sign","0"],
               env=dict(os.environ,GNUPGHOME=str(base/'signer')),check=True)
gpg=["/usr/bin/gpg","--homedir",str(base/'signer'),"--batch"]
key=subprocess.check_output([*gpg,"--with-colons","--list-keys"]).decode().split("fpr:::::::::")[1].split(":")[0]
stage=base/'stage'
stage.mkdir()
(stage/'certificate.asc').write_bytes(subprocess.check_output([*gpg,"--armor","--export",key]))
def rec(asset):
    data=asset.read_bytes()
    return {"path":"core/update/packages/"+asset.name,"sha256":hashlib.sha256(data).hexdigest(),"size":len(data)}
def make_pkg(name, version, dependency=None, arch="any", boot_file=False, conflict=None):
    out=io.BytesIO()
    with tarfile.open(fileobj=out,mode="w") as tar:
        def put(path,text):
            b=text.encode()
            node=tarfile.TarInfo(path)
            node.mode=0o644
            node.size=len(b)
            tar.addfile(node,io.BytesIO(b))
        put(".PKGINFO",f"pkgname = {name}\npkgbase = {name}\npkgver = {version}\npkgdesc = BrOS package fixture\nsize = 16\narch = {arch}\n"+
            (f"depend = {dependency}\n" if dependency else "") +
            (f"conflict = {conflict}\n" if conflict else ""))
        if boot_file:
            put("usr/lib/modules/test/vmlinuz", "fixture kernel\n")
        put(f"usr/share/bros-fixture/{name}",f"{version}\n")
    file=stage/f"{name}.pkg.tar.zst"
    file.write_bytes(subprocess.check_output(["/usr/bin/zstd","-q","-c"],input=out.getvalue()))
    signature=file.with_name(file.name+".sig")
    subprocess.run([*gpg,"--yes","--detach-sign","-o",signature,file],check=True)
    return {"name":name,"version":version,"arch":arch,"archive":rec(file),"signature":rec(signature)}
lib=make_pkg("bros-pkg-test-lib","1-1")
app=make_pkg("bros-pkg-test-app","1-1","bros-pkg-test-lib=1-1")
conf=base/'pacman.conf'
conf.write_text(f"[options]\nRootDir = {root}\nDBPath = {root}/var/lib/pacman\nCacheDir = {root}/var/cache/pacman/pkg\n")
def go(entries):
    manifest={"format":1,"fingerprint":key,"certificate":rec(stage/'certificate.asc'),"packages":entries}
    raw=json.dumps(manifest).encode()
    (stage/'manifest.json').write_bytes(raw)
    p.install_batch(stage,hashlib.sha256(raw).hexdigest(),root=root,host_config=conf)
def refuse(entries, message):
    try:
        go(entries)
    except p.PackageError as exc:
        assert message in str(exc), str(exc)
    except subprocess.CalledProcessError as exc:
        assert message in " ".join(map(str, exc.cmd)), exc
    else:
        raise AssertionError("Package transaction should have failed")


def version(name):
    return (root / "usr/share/bros-fixture" / f"bros-pkg-test-{name}").read_text().strip()


refuse([app], "-Up")
assert not (root / "usr/share/bros-fixture").exists()
go([app, lib])
assert version("app") == version("lib") == "1-1"
go([app, lib])
refuse([make_pkg("bros-pkg-test-app", "0-1")], "is newer")
refuse([make_pkg("bros-pkg-test-boot", "1-1", boot_file=True)], "coordinated boot update")
refuse([make_pkg("bros-pkg-test-conflict", "1-1", conflict="bros-pkg-test-app")], "-U")
upgrade = make_pkg("bros-pkg-test-app", "2-1", "bros-pkg-test-lib=1-1")
with conf.open("a") as config:
    config.write("IgnorePkg = bros-pkg-test-*\n")
refuse([upgrade], "held by your Pacman configuration")
conf.write_text(conf.read_text().split("IgnorePkg")[0])
signature = stage / "bros-pkg-test-app.pkg.tar.zst.sig"
authentic = signature.read_bytes()
signature.write_bytes(bytes(len(authentic)))
refuse([upgrade], "SHA-256 or size mismatch")
wrong_signature = upgrade | {"signature": rec(signature)}
refuse([wrong_signature], "--assert-signer")
signature.write_bytes(authentic)
refuse([upgrade | {"arch": "x86_64"}], "did not match the signed system package list")
assert version("app") == version("lib") == "1-1"
go([upgrade])
assert version("app") == "2-1"
print("Pacman installed the dependency batch and a verified upgrade. Repeat, holds, tampering, conflicts, and boot protections passed.")
