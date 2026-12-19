#!/usr/bin/env python3
"""Owner-only, read-only access to one identified Windows NTFS volume.

Block-device support is inspection and planning. Execution is reserved for
synthetic regular-file fixtures in a private, unprivileged user namespace.
Volume identity and NTFS flags are checked again before generating mount argv.
"""
import argparse
import json
import os
import pwd
import stat
import struct
import subprocess
import sys
from pathlib import Path
from uuid import UUID

PLAN_VERSION = 1
BASIC_DATA = "ebd0a0a2-b9e5-4433-87c0-68b6b72699c7"
# Partition types that hold Windows plumbing, never user files.
NOT_SHAREABLE = {
    "c12a7328-f81f-11d2-ba4b-00a0c93ec93b": "EFI system partition",
    "e3c9e316-0b5c-4db8-817d-f92df00215ae": "Microsoft reserved partition",
    "de94bba4-06d1-4d40-a16a-bfd50179d6ac": "Windows recovery partition",
    "5808c8aa-7e8f-42e0-85d2-e1e90434cfb3": "Windows dynamic disk metadata",
    "af9b60a0-1431-4f62-bc68-3311714a69ad": "Windows dynamic disk data",
    "e75caf8f-f680-4cee-afa3-b001e56efc2d": "Storage Spaces",
}
VOLUME_DIRTY = 0x0001
VOLUME_CHKDSK = 0x4000 | 0x8000      # chkdsk scheduled / modified by chkdsk
HIBERNATED = (b"hibr", b"wake")      # same signatures ntfs-3g refuses on
DRIVERS = ("ntfs3", "ntfs-3g")
# Mount options that would broaden access or touch the volume. Never emitted;
# checked again on the final argv as a guard against future edits.
FORBIDDEN_OPTIONS = {"force", "remove_hiberfile", "recover", "noacsrules", "rw",
                     "permissions", "acl", "showmeta"}
SKIP_USER_DIRS = {"all users", "default", "default user", "public", "defaultapppool",
                  "desktop.ini"}


class Refused(Exception):
    def __init__(self, code, text):
        super().__init__(text)
        self.code = code
        self.text = text


# ---------------------------------------------------------------- NTFS parsing

def parse_boot(sector):
    """Return NTFS geometry from a 512-byte boot sector or raise Refused."""
    if len(sector) < 512:
        raise Refused("short-read", "Could not read the volume's first sector.")
    oem = sector[3:11]
    if oem == b"-FVE-FS-":
        raise Refused("bitlocker", "This volume is BitLocker-encrypted. BrOS never unlocks it.")
    if oem != b"NTFS    ":
        raise Refused("not-ntfs", "This partition does not start with an NTFS boot sector.")
    if sector[510:512] != b"\x55\xaa":
        raise Refused("bad-boot", "The NTFS boot sector has no end marker.")
    bps, spc_raw = struct.unpack_from("<HB", sector, 0x0B)
    if bps not in (512, 1024, 2048, 4096):
        raise Refused("bad-boot", "Unsupported NTFS sector size %d." % bps)
    spc = spc_raw if spc_raw <= 0x80 else 1 << (256 - spc_raw)
    cluster = bps * spc
    total, mft_lcn, mirr_lcn = struct.unpack_from("<qqq", sector, 0x28)
    per_rec = struct.unpack_from("<b", sector, 0x40)[0]
    record = per_rec * cluster if per_rec > 0 else 1 << -per_rec
    serial = struct.unpack_from("<Q", sector, 0x48)[0]
    if record not in (1024, 4096) or total <= 0 or mft_lcn <= 0 or mirr_lcn <= 0:
        raise Refused("bad-boot", "The NTFS boot sector geometry is not plausible.")
    return {"sector_size": bps, "cluster": cluster, "size": (total + 1) * bps,
            "mft_offset": mft_lcn * cluster, "mirror_offset": mirr_lcn * cluster,
            "record": record,
            "serial": "%016X" % serial}


def _fixup(rec):
    rec = bytearray(rec)
    if rec[:4] != b"FILE":
        raise Refused("bad-mft", "The $Volume record is not an MFT FILE record.")
    usa_off, usa_count = struct.unpack_from("<HH", rec, 4)
    if usa_count < 2 or usa_off + 2 * usa_count > len(rec):
        raise Refused("bad-mft", "The $Volume record has a broken update sequence.")
    usn = rec[usa_off:usa_off + 2]
    for i in range(1, usa_count):
        end = i * 512
        if end > len(rec):
            break
        if rec[end - 2:end] != usn:
            raise Refused("torn-mft", "The $Volume record is torn (update sequence mismatch).")
        rec[end - 2:end] = rec[usa_off + 2 * i:usa_off + 2 * i + 2]
    return bytes(rec)


def parse_volume_record(rec):
    """Return flags, version and label from MFT record 3 ($Volume)."""
    rec = _fixup(rec)
    off = struct.unpack_from("<H", rec, 0x14)[0]
    info = None
    label = ""
    while off + 16 <= len(rec):
        kind, length = struct.unpack_from("<II", rec, off)
        if kind == 0xFFFFFFFF or length == 0 or off + length > len(rec):
            break
        if rec[off + 8] == 0:           # resident
            vlen, voff = struct.unpack_from("<IH", rec, off + 0x10)
            value = rec[off + voff:off + voff + vlen]
            if kind == 0x60:
                label = value.decode("utf-16-le", "replace")
            elif kind == 0x70 and len(value) >= 12:
                major, minor, flags = struct.unpack_from("<BBH", value, 8)
                info = {"version": "%d.%d" % (major, minor), "flags": flags}
        off += length
    if info is None:
        raise Refused("bad-mft", "The $Volume record has no volume information.")
    info["label"] = label
    info["dirty"] = bool(info["flags"] & VOLUME_DIRTY)
    info["chkdsk"] = bool(info["flags"] & VOLUME_CHKDSK)
    return info


def probe_ntfs(path):
    """Read-only NTFS facts from a device or image. Opens O_RDONLY only."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_CLOEXEC", 0))
    try:
        boot = parse_boot(os.pread(fd, 512, 0))
        rec = os.pread(fd, boot["record"], boot["mft_offset"] + 3 * boot["record"])
        mirror = os.pread(fd, boot["record"], boot["mirror_offset"] + 3 * boot["record"])
        if len(rec) != boot["record"] or len(mirror) != boot["record"]:
            raise Refused("short-read", "Could not read the $Volume record.")
        if rec != mirror:
            raise Refused("mirror-mismatch", "The NTFS metadata mirror disagrees with the "
                          "primary copy. Let Windows check the disk first.")
        boot.update(parse_volume_record(rec))
        return boot
    finally:
        os.close(fd)


# ------------------------------------------------------------ block device facts

def lsblk(target, run=subprocess.check_output):
    cols = "NAME,PATH,TYPE,SIZE,PARTUUID,PARTTYPE,FSTYPE,MOUNTPOINTS,RO,RM,TRAN,PKNAME,MAJ:MIN"
    out = json.loads(run(["lsblk", "-J", "-b", "-o", cols, target]))
    devs = out.get("blockdevices") or []
    if len(devs) != 1:
        raise Refused("ambiguous-device", "lsblk did not return exactly one device.")
    return devs[0]


def resolve_partuuid(partuuid, root="/dev/disk/by-partuuid"):
    try:
        partition = UUID(partuuid)
    except (TypeError, ValueError, AttributeError) as error:
        raise Refused("bad-partuuid", "Use a GPT partition GUID.") from error
    if not partition.int:
        raise Refused("bad-partuuid", "Use a nonzero GPT partition GUID.")
    link = Path(root) / str(partition)
    if not link.exists():
        raise Refused("missing", "No partition with PARTUUID %s is attached." % partuuid)
    return str(link.resolve())


def holders(name, sysfs="/sys/class/block"):
    h = Path(sysfs) / name / "holders"
    return sorted(p.name for p in h.iterdir()) if h.is_dir() else []


def gather(source, run=subprocess.check_output, sysfs="/sys/class/block"):
    """Facts for one source: a partition device, or (synthetic only) an image file."""
    st = os.stat(source)
    facts = {"source": source}
    if stat.S_ISREG(st.st_mode):
        facts.update(kind="image", size=st.st_size, partuuid=None, parttype=None,
                     mounted=_mounted_sources().count(os.path.realpath(source)) > 0,
                     holders=[], ro=False, removable=False, tran=None)
    elif stat.S_ISBLK(st.st_mode):
        d = lsblk(source, run)
        facts.update(kind=d.get("type"), name=d.get("name"), size=d.get("size"),
                     partuuid=(d.get("partuuid") or "").lower() or None,
                     parttype=(d.get("parttype") or "").lower() or None,
                     blkid_fstype=d.get("fstype"),
                     mounted=any(m for m in (d.get("mountpoints") or [])) or
                     os.path.realpath(source) in _mounted_sources(),
                     holders=holders(d.get("name", ""), sysfs), ro=bool(d.get("ro")),
                     removable=bool(d.get("rm")), tran=d.get("tran"),
                     majmin=d.get("maj:min"))
    else:
        raise Refused("not-a-device", "%s is neither a block device nor an image file." % source)
    try:
        facts["ntfs"] = probe_ntfs(source)
    except Refused as r:
        facts["ntfs_refusal"] = {"code": r.code, "text": r.text}
    return facts


def _mounted_sources(mountinfo="/proc/self/mountinfo"):
    try:
        lines = Path(mountinfo).read_text().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        tail = line.split(" - ", 1)
        if len(tail) == 2:
            parts = tail[1].split()
            if len(parts) >= 2 and parts[1].startswith("/"):
                out.append(os.path.realpath(parts[1]))
    return out


# --------------------------------------------------------------------- policy

def refusals(facts, mode="ro", plan=None, synthetic=False):
    """Every reason this source may not be mounted in this mode. Empty = allowed."""
    out = []

    def no(code, text):
        out.append({"code": code, "text": text})

    if mode not in ("ro", "rw"):
        no("bad-mode", "Mode must be ro or rw.")
    if "ntfs_refusal" in facts:
        r = facts["ntfs_refusal"]
        no(r["code"], r["text"])
    if facts["kind"] == "image":
        if not synthetic:
            no("image-needs-synthetic", "Image files are accepted only as synthetic test fixtures.")
    elif facts["kind"] != "part":
        no("not-partition", "Only a single partition can be shared, never a whole disk.")
    else:
        if synthetic:
            no("synthetic-on-device", "Synthetic fixture mode never touches a real block device.")
        ptype = facts.get("parttype")
        if ptype in NOT_SHAREABLE:
            no("system-partition", "This is a %s, not a data volume." % NOT_SHAREABLE[ptype])
        elif ptype != BASIC_DATA:
            no("unknown-type", "Partition type %s is not Microsoft basic data." % ptype)
        if (facts.get("blkid_fstype") or "").lower() == "bitlocker":
            no("bitlocker", "This volume is BitLocker-encrypted. BrOS never unlocks it.")
        if not facts.get("partuuid"):
            no("no-partuuid", "The partition has no PARTUUID to identify it by.")
        if facts.get("removable") or facts.get("tran") == "usb":
            no("removable", "Removable and USB volumes are not offered as Windows shares.")
    if facts.get("mounted"):
        no("mounted", "This volume is already mounted somewhere.")
    if facts.get("holders"):
        no("held", "Another storage layer holds this volume: %s." % ", ".join(facts["holders"]))
    ntfs = facts.get("ntfs")
    if ntfs and facts.get("size") is not None and ntfs["size"] > facts["size"]:
        no("size-mismatch", "The NTFS volume claims to be larger than its partition.")
    if mode == "rw":
        if facts["kind"] != "image" or not synthetic:
            no("rw-not-qualified", "Read/write Windows access is not qualified in this release.")
        if ntfs and (ntfs["dirty"] or ntfs["chkdsk"]):
            no("dirty", "Windows did not close this volume cleanly. Boot Windows and shut it down fully.")
    if plan is not None:
        out.extend(plan_mismatches(facts, plan))
    return out


def plan_mismatches(facts, plan):
    out = []
    ntfs = facts.get("ntfs") or {}
    want = plan["identity"]
    got = {"partuuid": facts.get("partuuid"), "parttype": facts.get("parttype"),
           "size": facts.get("size"), "serial": ntfs.get("serial"),
           "ntfs_size": ntfs.get("size")}
    for key, value in want.items():
        if got.get(key) != value:
            out.append({"code": "identity-changed",
                        "text": "The volume no longer matches the saved choice (%s)." % key})
    return out


def warnings(facts):
    ntfs = facts.get("ntfs") or {}
    out = []
    if ntfs.get("dirty") or ntfs.get("chkdsk"):
        out.append("Windows did not close this volume cleanly; recent Windows changes may be missing.")
    return out


def hibernation(mount_root):
    """'hibernated' when hiberfil.sys holds a live image (also Fast Startup)."""
    for name in ("hiberfil.sys", "Hiberfil.sys", "HIBERFIL.SYS"):
        p = Path(mount_root) / name
        try:
            with open(p, "rb") as f:
                head = f.read(4).lower()
        except FileNotFoundError:
            continue
        except OSError:
            return "unknown"
        return "hibernated" if head in HIBERNATED else "clean"
    return "clean"


def user_folders(mount_root):
    users = Path(mount_root) / "Users"
    try:
        names = sorted(p.name for p in users.iterdir() if p.is_dir())
    except OSError:
        return []
    return [n for n in names if n.lower() not in SKIP_USER_DIRS]


# ---------------------------------------------------------------- plan + argv

def make_plan(facts, owner, name, mode="ro", synthetic=False, driver="ntfs3"):
    bad = refusals(facts, mode, synthetic=synthetic)
    if bad:
        raise Refused(bad[0]["code"], bad[0]["text"])
    if driver not in DRIVERS:
        raise Refused("bad-driver", "Driver must be one of %s." % ", ".join(DRIVERS))
    check_name(name)
    user = pwd.getpwnam(owner) if isinstance(owner, str) else pwd.getpwuid(owner)
    if user.pw_uid == 0:
        raise Refused("root-owner", "The share owner must be a normal user, not root.")
    ntfs = facts["ntfs"]
    return {
        "version": PLAN_VERSION, "mode": mode, "driver": driver, "synthetic": synthetic,
        "source": facts["source"] if facts["kind"] == "image" else
        "/dev/disk/by-partuuid/" + facts["partuuid"],
        "owner": {"name": user.pw_name, "uid": user.pw_uid, "gid": user.pw_gid},
        "name": name, "label": ntfs["label"],
        "identity": {"partuuid": facts.get("partuuid"), "parttype": facts.get("parttype"),
                     "size": facts.get("size"), "serial": ntfs["serial"],
                     "ntfs_size": ntfs["size"]},
    }


def check_name(name):
    if not isinstance(name, str) or not 1 <= len(name) <= 32 or not all(c.isalnum() or c in "-_" for c in name):
        raise Refused("bad-name", "Share name may use letters, digits, - and _ only.")


def mountpoint(plan, base="/run/bros/windows"):
    return os.path.join(base, str(plan["owner"]["uid"]), plan["name"])


def mount_argv(plan, target, source=None):
    o = plan["owner"]
    opts = ["ro" if plan["mode"] == "ro" else "rw", "nosuid", "nodev", "noexec", "noatime",
            "uid=%d" % o["uid"], "gid=%d" % o["gid"], "umask=077"]
    if plan["driver"] == "ntfs-3g":
        opts.append("norecover")
        if plan["mode"] == "rw":
            opts.append("windows_names")
    elif plan["mode"] == "rw":
        opts.append("windows_names")
    if plan["synthetic"] and plan["driver"] == "ntfs3":
        opts.append("loop")
    for opt in opts:
        if opt.split("=", 1)[0] in FORBIDDEN_OPTIONS - ({"rw"} if plan["mode"] == "rw" else set()):
            raise Refused("forbidden-option", "Refusing forbidden mount option %s." % opt)
    src = source or plan["source"]
    if plan["driver"] == "ntfs-3g":
        return ["ntfs-3g", "-o", ",".join(opts), src, target]
    return ["mount", "-t", "ntfs3", "-o", ",".join(opts), "--", src, target]


def prepare_mountpoint(plan, base):
    """Create base/<uid>/<name>, owner-only. The uid directory blocks traversal."""
    o = plan["owner"]
    top = Path(base)
    top.mkdir(parents=True, exist_ok=True, mode=0o755)
    parent = top / str(o["uid"])
    for d in (parent, parent / plan["name"]):
        d.mkdir(exist_ok=True, mode=0o700)
        st = d.lstat()
        if not stat.S_ISDIR(st.st_mode):
            raise Refused("bad-mountpoint", "%s is not a plain directory." % d)
        if st.st_uid != o["uid"] and os.geteuid() == 0:
            os.chown(d, o["uid"], o["gid"])
        os.chmod(d, 0o700)
        if any(d.iterdir()) and d != parent:
            raise Refused("busy-mountpoint", "%s is not empty." % d)
    return str(parent / plan["name"])


def unit_text(plan, helper="/usr/lib/bros/windows/winshare.py"):
    """A oneshot service that re-checks the plan on every mount (not installed here)."""
    return (
        "[Unit]\n"
        "Description=BrOS read-only Windows files (%s)\n"
        "ConditionPathExists=/etc/bros/windows-share.json\n"
        "After=local-fs.target\n\n"
        "[Service]\n"
        "Type=oneshot\n"
        "RemainAfterExit=yes\n"
        "ExecStart=/usr/bin/python3 -I %s mount --plan /etc/bros/windows-share.json --execute\n"
        "ExecStop=/usr/bin/python3 -I %s unmount --plan /etc/bros/windows-share.json --execute\n\n"
        "[Install]\n"
        "WantedBy=multi-user.target\n" % (plan["name"], helper, helper))


# ------------------------------------------------------------------------ CLI

def _source(args):
    if getattr(args, "partuuid", None):
        return resolve_partuuid(args.partuuid)
    return args.source


def _load_plan(path):
    try:
        plan = json.loads(Path(path).read_text())
        if (plan["version"] != PLAN_VERSION or plan["mode"] not in ("ro", "rw")
                or plan["driver"] not in DRIVERS or type(plan["synthetic"]) is not bool):
            raise Refused("bad-plan", "Unsupported share plan version, driver, or mode.")
        check_name(plan["name"])
        owner = pwd.getpwnam(plan["owner"]["name"])
        if not owner.pw_uid or plan["owner"] != {"name": owner.pw_name, "uid": owner.pw_uid, "gid": owner.pw_gid}:
            raise Refused("bad-plan", "The share owner no longer matches a normal local account.")
        if plan["synthetic"]:
            if not Path(plan["source"]).is_absolute():
                raise Refused("bad-plan", "The fixture image path must be absolute.")
        else:
            if plan["mode"] == "rw":
                raise Refused("rw-not-qualified", "Read/write Windows access is awaiting qualification.")
            partition = UUID(plan["identity"]["partuuid"])
            if not partition.int or plan["source"] != f"/dev/disk/by-partuuid/{partition}":
                raise Refused("bad-plan", "The source must match the GPT partition GUID.")
        if set(plan["identity"]) != {"partuuid", "parttype", "size", "serial", "ntfs_size"}:
            raise Refused("bad-plan", "Incomplete volume identity.")
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as error:
        raise Refused("bad-plan", "Cannot read a valid saved Windows share plan.") from error
    return plan


def fixture_execution(plan):
    if not plan["synthetic"]:
        raise Refused("mount-not-qualified", "Use a mount preview for Windows partitions while execution is being qualified.")
    mappings = Path("/proc/self/uid_map").read_text().splitlines()
    if (os.geteuid() != 0 or not mappings or mappings[0].split()[:1] != ["0"]
            or int(mappings[0].split()[1]) == 0):
        raise Refused("fixture-namespace", "Run fixture mounts inside an unprivileged user and mount namespace.")
    if not stat.S_ISREG(os.stat(plan["source"]).st_mode):
        raise Refused("synthetic-on-device", "The fixture mount source must be a regular image file.")


def do_mount(plan, execute, base, run=subprocess.run, gather_fn=gather):
    if execute:
        fixture_execution(plan)
    source = plan["source"]
    if not plan["synthetic"]:
        source = resolve_partuuid(plan["identity"]["partuuid"])
    facts = gather_fn(source)
    bad = refusals(facts, plan["mode"], plan=plan, synthetic=plan["synthetic"])
    if bad:
        raise Refused(bad[0]["code"], bad[0]["text"])
    target = mountpoint(plan, base)
    report = {"source": source, "target": target, "mode": plan["mode"],
              "warnings": warnings(facts)}
    if plan["mode"] == "rw":
        # Read/write first proves a clean, non-hibernated state through a
        # read-only mount of the same source.
        probe = dict(plan, mode="ro")
        report["preflight"] = mount_argv(probe, target, source)
    report["argv"] = mount_argv(plan, target, source)
    if not execute:
        report["dry_run"] = True
        return report
    target = prepare_mountpoint(plan, base)
    if plan["mode"] == "rw":
        run(report["preflight"], check=True)
        try:
            state = hibernation(target)
        finally:
            run(["umount", "--", target], check=True)
        if state != "clean":
            raise Refused("hibernated", "Windows is hibernated or used Fast Startup. "
                          "Turn Fast Startup off and shut Windows down fully.")
    run(report["argv"], check=True)
    try:
        report["hibernation"] = hibernation(target)
        report["user_folders"] = user_folders(target)
        if report["hibernation"] != "clean":
            report["warnings"].append("Windows is hibernated or used Fast Startup; "
                                      "files may be out of date.")
        if plan["mode"] == "rw" and report["hibernation"] != "clean":
            raise Refused("hibernated", "Windows became hibernated; unmounting.")
    except Refused:
        run(["umount", "--", target], check=True)
        raise
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(prog="winshare", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("inspect", "plan"):
        p = sub.add_parser(name)
        g = p.add_mutually_exclusive_group(required=True)
        g.add_argument("--partuuid")
        g.add_argument("--source", help="device path, or an image file with --synthetic-fixture")
        p.add_argument("--mode", choices=("ro", "rw"), default="ro")
        p.add_argument("--synthetic-fixture", action="store_true")
        if name == "plan":
            p.add_argument("--owner", required=True)
            p.add_argument("--name", default="Windows")
            p.add_argument("--driver", choices=DRIVERS, default="ntfs3")
            p.add_argument("--out", required=True)
    for name in ("mount", "unmount", "unit"):
        p = sub.add_parser(name)
        p.add_argument("--plan", required=True)
        p.add_argument("--execute", action="store_true")
        p.add_argument("--base", default="/run/bros/windows")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "inspect":
            facts = gather(_source(args))
            facts["refusals"] = refusals(facts, args.mode, synthetic=args.synthetic_fixture)
            facts["warnings"] = warnings(facts)
            print(json.dumps(facts, indent=2))
            return 0 if not facts["refusals"] else 3
        if args.cmd == "plan":
            plan = make_plan(gather(_source(args)), args.owner, args.name, args.mode,
                             args.synthetic_fixture, args.driver)
            out = Path(args.out)
            fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                json.dump(plan, f, indent=2)
                f.write("\n")
            print(json.dumps(plan, indent=2))
            return 0
        plan = _load_plan(args.plan)
        if args.cmd == "unit":
            sys.stdout.write(unit_text(plan))
            return 0
        if args.cmd == "unmount":
            argv = ["umount", "--", mountpoint(plan, args.base)]
            if args.execute:
                fixture_execution(plan)
                subprocess.run(argv, check=True)
            print(json.dumps({"argv": argv, "dry_run": not args.execute}))
            return 0
        print(json.dumps(do_mount(plan, args.execute, args.base), indent=2))
        return 0
    except Refused as r:
        print(json.dumps({"refused": r.code, "text": r.text}), file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
