#!/usr/bin/env python3
"""Build a fixed-release profile matrix or assemble one signed, offline apply stage."""
import argparse
from datetime import date
import gzip
import io
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from fixed_release import (
    LEXAR, LEXAR_WELCOME_LOCK, NATIVE_RETIREMENTS, OID, PROFILE_FORMAT, PUBLIC_PREDECESSORS, RESOLVER_FIELDS, REVISION, authenticate, closure, db_fields, digest,
    directory, inspect_payload, lexar_welcome_profiles, make_generation, payload_metadata,
    profile_db_path, profile_lock, profile_name, profiles,
    read_manifest, require, select_manifest, verify_database, verify_lexar_evidence,
)
from fixed_release_adopter import expected, load_json


def pin(path):
    return {"sha256": digest(path), "size": path.stat().st_size}


def records(path, wanted):
    """Keep original desc bytes, including all resolver fields and PGPSIG."""
    result = {}
    with tarfile.open(path) as archive:
        for member in archive:
            if member.isfile() and member.name.endswith("/desc"):
                require(0 < member.size <= 65536, f"Invalid metadata size in {path}")
                data = archive.extractfile(member).read()
                fields = db_fields(data)
                key = tuple(fields["%SHA256SUM%"])
                if key in wanted:
                    require(key not in result, f"Duplicate metadata for {fields['%NAME%'][0]}")
                    result[key] = data
    return result


def write_db(path, rows):
    with path.open("xb") as file, gzip.GzipFile(filename="", fileobj=file, mode="wb", mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode="w") as archive:
            for name, data in sorted(rows.items()):
                member = tarfile.TarInfo(f"{name}/desc")
                member.size = len(data)
                member.mode = 0o644
                archive.addfile(member, io.BytesIO(data))


def archive_caches(origin, arch_date):
    if origin == "bros":
        return []
    if origin == "cachyos":
        return ["https://archive.cachyos.org/archive/cachyos",
                "https://build.cachyos.org/repo/x86_64/cachyos"]
    literal = arch_date.strftime("%Y/%m/%d")
    return [f"https://archive.archlinux.org/repos/{literal}/{origin}/os/x86_64"]


def build(args, output):
    require(args.sequence > 0, "Use a positive release sequence.")
    lock = load_json(args.lock.read_bytes())
    require(lock["revision"] == REVISION, "Use the oz5 inventory lock.")
    metadata = payload_metadata(args.qoopa)
    qoopa = {key: metadata[label][0] for key, label in
             (("name", "pkgname"), ("version", "pkgver"), ("arch", "arch"))} | pin(args.qoopa)
    require(qoopa["name"] == "bros-qoopa" and qoopa["arch"] == "x86_64",
            "Use the x86_64 bros-qoopa package.")
    manifest = {"format": PROFILE_FORMAT, "sequence": args.sequence, "revision": REVISION,
                "lock": pin(args.lock), "qoopa": qoopa,
                "profiles": {profile_name(groups): {} for groups in profiles()}}
    if args.retire_package:
        manifest.update(retirements=sorted(args.retire_package), root_hooks=True)
    all_groups = list(max(profiles(), key=len))
    expected(lock, all_groups)
    all_rows = closure(lock, select_manifest(manifest, all_groups))
    evidence = None
    if args.lexar_supplement:
        evidence = load_json(args.lexar_supplement.read_bytes())
        verify_lexar_evidence(evidence, manifest["lock"]["sha256"])
        require(args.pins["extra"] == evidence["extra_db_sha256"], "Use the qualified Lexar extra database source.")
        all_rows.update(evidence["packages"])
    by_origin = {}
    for origin in sorted({row["origin"] for row in all_rows.values()} - {"bros"}):
        source = args.sync / f"{origin}.db"
        require(digest(source) == args.pins[origin], f"Source database SHA-256 differs for {origin}.")
        wanted = {(row["sha256"],) for row in all_rows.values() if row["origin"] == origin}
        by_origin[origin] = records(source, wanted)
    fields = {RESOLVER_FIELDS[key]: values for key, values in metadata.items() if key in RESOLVER_FIELDS}
    for field, key in (("NAME", "name"), ("VERSION", "version"), ("ARCH", "arch"),
                       ("FILENAME", "filename"), ("CSIZE", "size"), ("SHA256SUM", "sha256")):
        fields[field] = [str(all_rows["bros-qoopa"][key])]
    desc = "\n\n".join(f"%{field}%\n" + "\n".join(values) for field, values in fields.items())
    by_origin["bros"] = {(qoopa["sha256"],): (desc + "\n").encode()}
    for groups in profiles():
        name = profile_name(groups)
        variant = output / name
        variant.mkdir()
        rows = closure(lock, select_manifest(manifest, list(groups)))
        for origin in sorted({row["origin"] for row in rows.values()}):
            path = variant / f"{origin}.db"
            write_db(path, {f"{row['name']}-{row['version']}": by_origin[origin][(row["sha256"],)]
                            for row in rows.values() if row["origin"] == origin})
            verify_database(path, origin, rows)
            manifest["profiles"][name][origin] = pin(path) | {"cache": archive_caches(origin, args.arch_date)}
    if evidence is not None:
        extra_databases = {name: {"cache": [evidence["cache"]]} for name in lexar_welcome_profiles()}
        manifest["lexar_welcome"] = {"evidence": evidence, "extra_databases": extra_databases}
        for groups in profiles():
            name = profile_name(groups)
            if name not in extra_databases:
                continue
            variant = select_manifest(manifest, list(groups), LEXAR)
            rows = closure(profile_lock(lock, variant), variant)
            path = output / profile_db_path(variant, "extra")
            path.parent.mkdir()
            write_db(path, {f"{row['name']}-{row['version']}": by_origin["extra"][(row["sha256"],)]
                            for row in rows.values() if row["origin"] == "extra"})
            verify_database(path, "extra", rows)
            extra_databases[name].update(pin(path))
    inspect_payload(args.qoopa, qoopa, output / "base/bros.db")
    (output / "fixed-release.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")


def predecessor_policy(arguments):
    previous = {
        REVISION: "v2026.11.0",
        LEXAR: "v2026.11.0",
    }
    for arg in arguments:
        version, separator, commit = arg.partition("=")
        require(separator and re.fullmatch(r"v2026\.11\.[0-9]+", version)
                and OID.fullmatch(commit),
                "Use --public-predecessor v2026.11.N=FULL_PUBLIC_COMMIT.")
        require(previous.get(commit, version) == version,
                f"Conflicting predecessor versions for {commit}.")
        previous[commit] = version
    return {"format": "bros-fixed-release-predecessors-v1", "predecessors": previous}


def candidate(args, output):
    policy = predecessor_policy(args.public_predecessor)
    require(args.lexar_supplement or digest(args.lock) != LEXAR_WELCOME_LOCK,
            "Supply --lexar-supplement for the qualified factory candidate.")
    # Generate an overlay for the reviewed public candidate checkout before
    # the maintainer signs it. The signed tag cannot contain its own bundle.
    update = output / "core/update"
    matrix = update / "fixed-release-data"
    matrix.mkdir(parents=True)
    build(args, matrix)
    (matrix / "fixed-release.json").rename(update / "fixed-release.json")
    shutil.copyfile(args.lock, matrix / "lock.json")
    shutil.copyfile(args.qoopa, matrix / "bros-qoopa.pkg.tar.zst")
    (update / "fixed-release-predecessors.json").write_text(json.dumps(policy, sort_keys=True, indent=2) + "\n")


def assemble(args, output):
    groups = args.profile.split("+") if args.profile != "base" else []
    require(tuple(groups) in set(profiles()), "Choose a factory profile using sorted group names.")
    pending = {"tag": args.tag, "commit": args.commit, "sequence": args.sequence, "selected": groups}
    factory = {"lexar": LEXAR, "oz5": REVISION}.get(args.factory)
    if args.predecessor == LEXAR and factory is None:
        factory = LEXAR
    require((args.predecessor is None) == (factory is None), "Use --factory with the exact --predecessor.")
    if factory is not None:
        pending.update(predecessor=args.predecessor, factory=factory)
    for path, name in ((args.bundle, "release.bundle"), (args.lock, "lock.json"),
                       (args.qoopa, "bros-qoopa.pkg.tar.zst")):
        shutil.copyfile(path, output / name)
    with tempfile.TemporaryDirectory(dir=output.parent) as temporary, directory(output) as stage:
        work = Path(temporary)
        manifest, _ = authenticate(work, stage, pending, args.anchor.read_text())
        manifest = select_manifest(manifest, groups, factory)
        lock, payload = read_manifest(manifest, pending, stage, work)
        rows = closure(lock, manifest)
        for origin in sorted({row["origin"] for row in rows.values()}):
            name = f"{origin}.db"
            shutil.copyfile(args.matrix / profile_db_path(manifest, origin), output / name)
        with directory(output) as completed_stage:
            config = make_generation(completed_stage, manifest, lock, work / "repo", work / "repo")
        try:
            inspect_payload(payload, manifest["qoopa"], config.parent / "repo-bros.db")
        finally:
            config.parent.chmod(0o700)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    builder = commands.add_parser("build", help="generate unsigned manifest and frozen databases")
    publisher = commands.add_parser("candidate", help="generate the eight-profile signed candidate overlay")
    publisher.add_argument("--public-predecessor", action="append", default=[], metavar="TAG=COMMIT",
                           help="qualified v2026.11.x public predecessor, repeat as needed")
    for command in (builder, publisher):
        command.add_argument("--retire-package", action="append", default=[],
                             choices=sorted(NATIVE_RETIREMENTS),
                             help="declare a signed factory package retirement, repeat for each package")
        command.add_argument("--lexar-supplement", type=Path,
                             help="verified installer/factory/fixed-release/lexar-welcome.json")
        command.add_argument("--sync", type=Path, required=True)
        command.add_argument("--inputs", type=Path, required=True, help="reviewed factory oz5-inputs.json")
        command.add_argument("--arch-date", type=date.fromisoformat, required=True,
                             help="qualified Arch Linux Archive date (YYYY-MM-DD)")
    assembler = commands.add_parser("assemble", help="verify signed bundle and assemble one profile")
    assembler.add_argument("--bundle", type=Path, required=True)
    assembler.add_argument("--anchor", type=Path, required=True)
    assembler.add_argument("--matrix", type=Path, required=True)
    assembler.add_argument("--tag", required=True)
    assembler.add_argument("--commit", required=True)
    assembler.add_argument("--profile", required=True)
    assembler.add_argument("--predecessor", choices=PUBLIC_PREDECESSORS,
                           help="exact public predecessor commit for the retained factory profile")
    assembler.add_argument("--factory", choices=["oz5", "lexar"],
                           help="retained factory media lineage for the supplied public predecessor")
    for command in (builder, publisher, assembler):
        command.add_argument("--lock", type=Path, required=True)
        command.add_argument("--qoopa", type=Path, required=True)
        command.add_argument("--sequence", type=int, required=True)
        command.add_argument("destination", type=Path)
    args = parser.parse_args()
    destination = args.destination.absolute()
    require(not destination.exists() and not destination.is_symlink(), "Choose a new output directory.")
    with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
        output = Path(temporary) / "output"
        output.mkdir()
        if args.command in {"build", "candidate"}:
            inputs = load_json(args.inputs.read_bytes())
            require(inputs["revision"] == REVISION, "Use the reviewed oz5 database pins.")
            require(args.arch_date.isoformat() == "2026-11-26",
                    "Arch archive date differs from the reviewed oz5 inputs.")
            args.pins = inputs["databases"]
            (build if args.command == "build" else candidate)(args, output)
        else:
            assemble(args, output)
        output.rename(destination)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError, subprocess.SubprocessError) as error:
        sys.exit(f"Fixed release stage: {error}")
