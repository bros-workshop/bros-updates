"""house-build.json receipts: format 1 (Front Door) and format 2 (one per package), plus bad cases."""
import os as _tg_o, sys as _tg_s; _tg_s.path.insert(0, _tg_o.path.join(_tg_o.path.dirname(_tg_o.path.abspath(__file__)), "../..", "tools")); import testguard_check; testguard_check.guard(); del _tg_s.path[0]  # test guard: docs/TEST-GUARD.md

import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / "tools" / "house-package-build.py"
# Front Door's real format-1 receipt from its qualification (d343ca8ec019), kept as a fixture.
FRONT_DOOR = Path(__file__).resolve().parent / "fixtures/house/front-door-format1.json"
spec = importlib.util.spec_from_file_location("house_package_build", TOOL)
hpb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hpb)

n_ok = n_bad = 0


def check(label, cond):
    global n_ok, n_bad
    if cond:
        n_ok += 1
    else:
        n_bad += 1
        print("FAIL:", label)


def accepts(receipt):
    try:
        hpb.verify_receipt(receipt)
        return True
    except ValueError:
        return False


SHA = "ab" * 32
COMMIT = "c" * 40


def example(fork, role, path, stock, ship, **more):
    pkg = {"name": ship, "sha256": SHA, "size": 1000, "ship": True}
    return {"format": 2, "fork": {"name": fork, "role": role}, "fork_commit": COMMIT, "source_date_epoch": 1796526483,
            "build_path": path, "builder_sha256": SHA, "builder_material": {"kind": "rootfs-archive", "name": "b.tar.zst"},
            "builder": {"receipt": {"name": "builder-receipt.json", "sha256": SHA, "size": 200},
                        "makepkg_conf_sha256": SHA, "arch_rule": "x86-64-generic"},
            "stock": stock, "ship": ship, "packages": [pkg],
            "metadata": {"provides": [], "scriptlet": False}, "abi": {},
            "audit": {"builds": 2, "isa": {}, "logs": [{"name": "build-1.log", "sha256": SHA, "size": 5}]},
            "source": {"name": "source.tar.gz", "sha256": SHA, "size": 5000}, "reproduced": True,
            "replay": {"tool_sha256": SHA, "verified": True}} | more


EXAMPLES = {
    "halfpipe": example("halfpipe", "compositor", "/var/tmp/halfpipe/build",
                        {"name": "hyprland", "version": "0.57.2-2", "arch": "x86_64", "origin": "extra"},
                        "bros-halfpipe-0.57.2-1-x86_64.pkg.tar.zst",
                        abi={"gcc": "16.2.1+r23+gd564253eb6c8-1", "aquamarine": "0.16.0-1"},
                        pinned_files={"usr/bin/Hyprland": SHA}),
    "limine": example("limine", "bootloader", "/var/tmp/limine/build",
                      {"name": "limine", "version": "12.11.1-1", "arch": "x86_64", "origin": "cachyos", "sha256": SHA},
                      "bros-limine-12.11.1-1-x86_64.pkg.tar.zst",
                      pinned_files={"usr/share/limine/BOOTX64.EFI": SHA}),
    "panel-kit": example("quickshell", "toolkit", "/var/tmp/bros-qs/build",
                         {"name": "quickshell", "version": "0.3.2-1", "arch": "x86_64", "origin": "extra"},
                         "bros-quickshell-0.3.2-1-x86_64.pkg.tar.zst", abi={"qt6-base": "6.12.1-1"}),
    "front-door": example("bros-sign-in", "greeter", "/var/tmp/front-door/build",
                          {"name": "sddm", "version": "0.21.0-6", "arch": "x86_64", "origin": "cachyos"},
                          "bros-sign-in-0.21.0-2-x86_64.pkg.tar.zst", abi={"qt6-base": "6.12.1-1"}),
}

with tempfile.TemporaryDirectory() as tmp:
    copied = Path(tmp) / "house-build.json"
    copied.write_bytes(FRONT_DOOR.read_bytes())
    receipt = json.loads(copied.read_text())
    check("Front Door receipt is format 1 (no format field)", "format" not in receipt and accepts(receipt))
    check("format 1 may name format 1", accepts(receipt | {"format": 1}))
    done = subprocess.run([sys.executable, "-IB", str(TOOL), "verify", str(copied)], capture_output=True, text=True)
    check("verify subcommand accepts Front Door", done.returncode == 0 and "receipt ok" in done.stdout)
    bad = Path(tmp) / "bad.json"
    bad.write_text(json.dumps(receipt | {"reproduced": False}))
    done = subprocess.run([sys.executable, "-IB", str(TOOL), "verify", str(bad)], capture_output=True, text=True)
    check("verify subcommand rejects reproduced false", done.returncode == 1 and "reproduced" in done.stderr)

for name, item in EXAMPLES.items():
    check(f"format 2 {name} accepted", accepts(item))

base = EXAMPLES["front-door"]


def mutated(change):
    item = copy.deepcopy(base)
    change(item)
    return item


def second_shipped(item):
    item["packages"].append({"name": "extra-1-x86_64.pkg.tar.zst", "sha256": SHA, "size": 5, "ship": True})


def unshipped_missing_flag(item):
    item["packages"].append({"name": "extra-1-x86_64.pkg.tar.zst", "sha256": SHA, "size": 5})


BAD = {
    "two shipped packages": second_shipped,
    "extra package without ship false": unshipped_missing_flag,
    "ship names no package": lambda i: i.update(ship="nothing.pkg.tar.zst"),
    "missing stock": lambda i: i.pop("stock"),
    "missing ship": lambda i: i.pop("ship"),
    "reproduced false": lambda i: i.update(reproduced=False),
    "reproduced a string": lambda i: i.update(reproduced="true"),
    "unknown format 3": lambda i: i.update(format=3),
    "format a string": lambda i: i.update(format="2"),
    "size a string": lambda i: i["packages"][0].update(size="10"),
    "size a bool": lambda i: i["packages"][0].update(size=True),
    "short sha": lambda i: i["source"].update(sha256="abc"),
    "build path outside var tmp": lambda i: i.update(build_path="/home/x/build"),
    "stock arch wrong": lambda i: i["stock"].update(arch="aarch64"),
    "stock origin unknown": lambda i: i["stock"].update(origin="aur"),
    "fork role unknown": lambda i: i["fork"].update(role="wizard"),
    "abi value not a string": lambda i: i.update(abi={"qt6-base": 6}),
    "unknown top-level field": lambda i: i.update(surprise=1),
    "missing packages": lambda i: i.pop("packages"),
    "empty packages": lambda i: i.update(packages=[]),
    "audit builds 3": lambda i: i["audit"].update(builds=3),
    "duplicate package names": lambda i: i["packages"].append(dict(i["packages"][0], ship=False)),
}
for label, change in BAD.items():
    check(f"rejects {label}", not accepts(mutated(change)))

fd1 = json.loads(FRONT_DOOR.read_text())
check("format 1 without stock is fine, without source is not", accepts(fd1) and not accepts({k: v for k, v in fd1.items() if k != "source"}))
check("format 1 reproduced false rejected", not accepts(fd1 | {"reproduced": False}))

print(f"{n_ok} ok, {n_bad} failed")
sys.exit(1 if n_bad else 0)
