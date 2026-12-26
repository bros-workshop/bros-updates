#!/usr/bin/env python3
"""Build a fixed-release profile matrix or assemble one signed, offline apply stage."""
import argparse
import base64
from datetime import date
import gzip
import hashlib
import io
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from fixed_release import (
    HALFPIPE, HALFPIPE_LIBRARIES, HALFPIPE_MODULES, HOUSE_DIRECTORY, LEXAR, LEXAR_WELCOME_LOCK, NATIVE_RETIREMENTS, OID, PROFILE_FORMAT, PUBLIC_PREDECESSORS,
    RESOLVER_FIELDS, REVISION, authenticate, closure, db_fields, digest, house_rows, package_blob,
    directory, inspect_payload, lexar_welcome_profiles, make_generation, payload_metadata,
    profile_db_path, profile_lock, profile_name, profiles,
    read_manifest, require, select_manifest, verify_database, verify_lexar_evidence, write_blob,
)
from fixed_release_adopter import expected, load_json
from update import (ORIGIN_FILE, PUBLIC_STABLE, SOURCE_MIGRATION_FILE, UpdateError, signed_origin,
                    signed_source_migration)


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


def package_desc(row, metadata):
    fields = {RESOLVER_FIELDS[key]: values for key, values in metadata.items() if key in RESOLVER_FIELDS}
    for field, key in (("NAME", "name"), ("VERSION", "version"), ("ARCH", "arch"),
                       ("FILENAME", "filename"), ("CSIZE", "size"), ("SHA256SUM", "sha256")):
        fields[field] = [str(row[key])]
    desc = "\n\n".join(f"%{field}%\n" + "\n".join(values) for field, values in fields.items())
    return (desc + "\n").encode()


def shell_package(path):
    """The signed row and the resolver fields of a bros-qoopa archive."""
    metadata = payload_metadata(path)
    qoopa = {key: metadata[label][0] for key, label in
             (("name", "pkgname"), ("version", "pkgver"), ("arch", "arch"))} | pin(path)
    require(qoopa["name"] == "bros-qoopa" and qoopa["arch"] == "x86_64",
            "Use the x86_64 bros-qoopa package.")
    return qoopa, metadata


def added_package(origin, archive, caches):
    """The signed row and resolver record of a distribution package a release adds. Its detached
    signature lies beside it as ARCHIVE.sig, and the install checks it against the distribution's keyring."""
    metadata = payload_metadata(archive)
    signature = Path(f"{archive}.sig").read_bytes()
    row = {key: metadata[label][0] for key, label in
           (("name", "pkgname"), ("version", "pkgver"), ("arch", "arch"))} | pin(archive)
    row |= {"origin": origin, "filename": archive.name, "locators": [f"{url}/{quote(archive.name)}" for url in caches],
            "signature": {"base64": base64.b64encode(signature).decode(), "evidence": f"{archive.name}.sig",
                          "sha256": hashlib.sha256(signature).hexdigest()}}
    return row, package_desc(row, metadata) + f"\n%PGPSIG%\n{row['signature']['base64']}\n".encode()


def build(args, output):
    require(args.sequence > 0, "Use a positive release sequence.")
    lock = load_json(args.lock.read_bytes())
    require(lock["revision"] == REVISION, "Use the oz5 inventory lock.")
    qoopa, metadata = shell_package(args.qoopa)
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
    by_origin["bros"] = {(qoopa["sha256"],): package_desc(all_rows["bros-qoopa"], metadata)}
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


def build_file(receipt, item):
    name = item["name"]
    require(isinstance(name, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.+:-]*", name),
            "Invalid filename in house build receipt.")
    path = receipt.parent / name
    require(path.is_file() and not path.is_symlink() and pin(path) == {k: item[k] for k in ("sha256", "size")},
            f"{name} differs from the house build receipt.")
    return path


def check_toolkit(lock, name, receipt, fields):
    """Keep the Welcome rollback pin and private Qt interfaces in sync."""
    welcome = lock["groups"]["welcome"]
    require(name == "bros-quickshell" and fields.get("replaces") == ["quickshell"],
            "The production toolkit must replace stock Quickshell.")
    require("quickshell" in welcome and receipt.get("stock", {}).get("sha256") == welcome["quickshell"],
            "The toolkit receipt must identify the exact Welcome rollback package.")
    selected = lock["groups"]["base"] | welcome
    for module in ("qt6-base", "qt6-declarative", "qt6-svg", "qt6-wayland", "qt6-shadertools"):
        version = lock["packages"].get(selected.get(module), {}).get("version")
        key = "makedepend" if module == "qt6-shadertools" else "depend"
        require(version and receipt.get("abi", {}).get(module) == version
                and f"{module}={version}" in fields.get(key, []),
                f"The toolkit build and package must match the frozen {module}.")


def check_bootloader(lock, name, receipt, fields):
    """Bind the house loader to the exact stock Limine every profile installs today."""
    require(name == "bros-limine" and fields.get("replaces") == ["limine"],
            "The production loader must be bros-limine replacing stock Limine.")
    stock = lock["groups"]["base"].get("limine")
    require(stock and receipt.get("stock", {}).get("sha256") == stock
            and receipt["stock"].get("version") == lock["packages"].get(stock, {}).get("version"),
            "The loader receipt must identify the exact stock Limine in the signed lock.")


def check_halfpipe(lock, name, receipt, fields, archive, pool, matrix):
    """Bind the ABI, module files and offline repair archives to this generation."""
    base = lock["groups"]["base"]
    stock = lock["packages"][base["hyprland"]]
    require(name == HALFPIPE and receipt.get("ship") == archive.name
            and receipt.get("stock", {}).get("sha256") == stock["sha256"]
            and receipt["stock"].get("version") == stock["version"] == "0.57.2-2",
            "Halfpipe needs the exact stock Hyprland rollback package.")
    revision = receipt["fork_commit"]
    require(re.fullmatch(r"[0-9a-f]{40}", revision), "Invalid Halfpipe commit.")
    prefix = f"usr/lib/bros-halfpipe/{revision}/"
    with tarfile.open(archive) as package:
        manifest = package.extractfile(prefix + "manifest").read(4096).decode().splitlines()
        require(len(manifest) == len(HALFPIPE_MODULES) + 2 and re.fullmatch("[0-9a-f]{40}", manifest[1])
                and manifest[0] == revision + "_aq_0.16_hu_0.14_hg_0.7_hc_0.1_hlg_0.6",
                "Halfpipe has a different module ABI or source identity.")
        for filename in HALFPIPE_MODULES:
            with package.extractfile(prefix + filename) as stream:
                checksum = hashlib.file_digest(stream, "sha256").hexdigest()
            require(f"{checksum}  {filename}" in manifest[2:], f"Halfpipe module differs: {filename}")
    for lib in (*HALFPIPE_LIBRARIES, "gcc"):
        row = lock["packages"][base[lib]]
        require(receipt.get("abi", {}).get(lib) == row["version"], f"Halfpipe needs the frozen {lib}.")
        if lib == "gcc":
            continue
        require(f"{lib}={row['version']}" in fields.get("depend", []), f"Halfpipe must pin {lib}.")
        destination = matrix / "packages" / row["filename"]
        if not destination.is_file() and pool:
            destination.parent.mkdir(exist_ok=True)
            shutil.copyfile(pool / row["filename"], destination)
        require(destination.is_file() and pin(destination) == {k: row[k] for k in ("size", "sha256")},
                f"Supply the locked {row['filename']} ({row['size']} bytes) with --halfpipe-libraries.")


def stage_file(path, parent, name=None):
    parent.mkdir(parents=True, exist_ok=True)
    destination = parent / (name or path.name)
    require(not destination.is_symlink() and (not destination.exists() or pin(destination) == pin(path)),
            f"Conflicting house artifact {path.name}.")
    if not destination.exists():
        shutil.copyfile(path, destination)


def locked_archive(row, pool, destination):
    """Copy one archive of the lock out of a folder or a sealed tar, and check it."""
    if pool.is_dir():
        shutil.copyfile(pool / row["filename"], destination)
    else:
        with tarfile.open(pool) as sealed:
            member = next((item for item in sealed if item.isfile() and Path(item.name).name == row["filename"]), None)
            require(member is not None, f"{pool} lacks {row['filename']}.")
            with sealed.extractfile(member) as archive, destination.open("xb") as copy:
                shutil.copyfileobj(archive, copy)
    require(pin(destination) == {key: row[key] for key in ("size", "sha256")},
            f"{row['filename']} differs from the signed lock.")


def include_group(group, pool, before, manifest, lock, source, matrix):
    """Give every profile a locked group. Returns the solver records of its packages.

    The release carries what a PC with an NVIDIA card doesn't have yet. The other parts are NVIDIA's own too, so an
    installer has them, and a PC without that card gets them from the package archive."""
    require(group not in before.get("included_groups", ()), f"The predecessor already includes {group}.")
    manifest["included_groups"] = sorted([*manifest.get("included_groups", []), group])
    present = closure(lock, select_manifest(before, ["nvidia"]))
    packages = matrix / "packages"
    packages.mkdir(exist_ok=True)
    for name, row in closure(lock, select_manifest(manifest, ["nvidia"])).items():
        if name not in present and not (packages / package_blob(row)).exists():
            locked_archive(row, pool, packages / package_blob(row))
            print(f"{group}: {row['filename']} ({row['size']:,} bytes)", flush=True)
    wanted = {(key,) for key in lock["groups"][group].values()}
    found = {}
    for origin in before["profiles"][group]:
        found.update(records(source / group / f"{origin}.db", wanted))
    require(found.keys() == wanted, f"The predecessor's databases lack packages of {group}.")
    return found


def house_candidate(args, output):
    source = args.base / HOUSE_DIRECTORY
    matrix = output / HOUSE_DIRECTORY
    update_path = source.parent / "fixed-release.json"
    before = load_json(update_path.read_bytes())
    require(before["format"] == PROFILE_FORMAT and before.get("root_hooks") is True
            and before["sequence"] < args.sequence and 1 <= args.minimum_base <= before["sequence"],
            "Use a prior stock or house system-generation overlay and an advancing sequence.")
    lock = load_json((source / "lock.json").read_bytes())
    require(pin(source / "lock.json") == before["lock"], "Base overlay lock differs from its manifest.")
    manifest = load_json(update_path.read_bytes())
    manifest.update(sequence=args.sequence, minimum_base=args.minimum_base)
    # Stock and installed systems consume the same signed target. Preserve
    # the sealed source inventory and rebuild every affected solver database.
    if before["lock"]["sha256"] == LEXAR_WELCOME_LOCK:
        manifest["retirements"] = sorted(NATIVE_RETIREMENTS)
    houses = manifest.setdefault("house_packages", {})
    require(houses or args.house_package or args.shell or args.addition or args.include_group, "Provide at least one house package or carry forward a house generation.")
    shutil.copytree(source, matrix)
    # Rebuild the house subset. Only remove exact predecessor names from
    # this disposable copy (through 12.4 Git paths carried versions).
    for entry in house_rows(before).values():
        package = entry["package"]
        for name in (package["filename"], package_blob(package)):
            (matrix / "packages" / name).unlink(missing_ok=True)
    policy = update_path.with_name("fixed-release-predecessors.json")
    if policy.is_file():
        shutil.copyfile(policy, matrix.parent / policy.name)
    shell = {}
    if args.shell:
        qoopa, fields = shell_package(args.shell)
        require(qoopa["version"] != before["qoopa"]["version"], "Give a changed shell package a new version.")
        manifest["qoopa"] = qoopa
        shutil.copyfile(args.shell, matrix / "bros-qoopa.pkg.tar.zst")
        row = qoopa | {"filename": f"bros-qoopa-{qoopa['version']}-x86_64.pkg.tar.zst"}
        shell[(qoopa["sha256"],)] = package_desc(row, fields)
    added = {}
    for origin, path in args.addition:
        archive = Path(path)
        row, record = added_package(origin, archive, before["profiles"]["base"][origin]["cache"])
        known = manifest.setdefault("additional_packages", {})
        require(row["name"] not in known and row["name"] not in manifest.get("additions", []),
                f"The predecessor already adds {row['name']}.")
        known[row["name"]] = row
        manifest["additions"] = sorted([*manifest.get("additions", []), row["name"]])
        added[(row["sha256"],)] = record
        stage_file(archive, matrix / "packages", package_blob(row))
    for group, pool in args.include_group:
        added.update(include_group(group, Path(pool), before, manifest, lock, source, matrix))
    reviewed, found = {}, set()
    for selection, build_path in args.house_package:
        stock, _, name = selection.partition("=")
        name = name or (HALFPIPE if stock == "hyprland" else f"bros-{stock}")
        require(stock not in reviewed, f"Duplicate house submission for {stock}.")
        receipt = Path(build_path)
        build_info = load_json(receipt.read_bytes())
        require(build_info.get("reproduced") is True or args.allow_unreproduced_qa,
                "Supply a reproduced build receipt. --allow-unreproduced-qa is for disposable guests only.")
        pattern = re.compile(rf"{re.escape(name)}-[^-]+-[^-]+-(?:x86_64|any)[.]pkg[.]tar[.]zst")
        choices = [item for item in build_info["packages"] if pattern.fullmatch(item["name"])]
        require(len(choices) == 1, f"Select one {name} package from the build receipt.")
        archive = build_file(receipt, choices[0])
        source_pin = {key: build_info["source"][key] for key in ("name", "size", "sha256")}
        corresponding = build_file(receipt, source_pin)
        fields = payload_metadata(archive, house=True)
        if stock == "quickshell" and build_info.get("reproduced") is True:
            check_toolkit(lock, name, build_info, fields)
        if stock == "hyprland":
            check_halfpipe(lock, name, build_info, fields, archive, args.halfpipe_libraries, matrix)
        if stock == "sddm":
            rollback = lock["groups"]["base"].get(stock)
            require(rollback and build_info.get("stock", {}).get("sha256") == rollback
                    and build_info["stock"].get("version") == lock["packages"][rollback]["version"],
                    "Front Door must identify the exact SDDM rollback package.")
            for module in ("qt6-base", "qt6-declarative", "pam"):
                version = lock["packages"][lock["groups"]["base"][module]]["version"]
                require(build_info.get("abi", {}).get(module) == version,
                        f"Front Door must match the frozen {module}.")
        if stock == "limine":
            check_bootloader(lock, name, build_info, fields)
        row = {key: fields[field][0] for key, field in (("name", "pkgname"), ("version", "pkgver"), ("arch", "arch"))}
        row |= pin(archive) | {"origin": "bros", "filename": archive.name}
        houses[stock] = {key: build_info[key] for key in ("fork_commit", "builder_sha256", "source_date_epoch")}
        houses[stock].update(package=row, source=source_pin)
        house_rows(manifest)
        stage_file(archive, matrix / "packages", package_blob(row))
        stage_file(corresponding, args.attach_sources)
        reviewed[stock] = row, package_desc(row, fields), archive

    def regenerate(groups, factory, origins):
        base = select_manifest(before, groups, factory)
        target = select_manifest(manifest, groups, factory)
        old = closure(profile_lock(lock, base), base)
        new = closure(profile_lock(lock, target), target)
        repositories = {row["origin"] for row in new.values()} - {row["origin"] for row in old.values()}
        require({row["origin"] for row in old.values()} <= {row["origin"] for row in new.values()}
                and (not repositories or args.include_group),
                "House replacements must keep the signed profile's repository set.")
        for origin in origins if factory == LEXAR else [*origins, *sorted(repositories)]:
            relative = Path(profile_db_path(target, origin))
            variant = profile_name(groups)
            database = source / relative
            if origin in repositories:
                # A repository only the included group uses. Its cache address is another profile's.
                pinned = next(row[origin] for row in before["profiles"].values() if origin in row)
            else:
                pinned = base["databases"][origin]
                require(pin(database) == {key: pinned[key] for key in ("size", "sha256")},
                        f"Base database {relative} differs from its pin.")
                verify_database(database, origin, old)
            rows = {name: row for name, row in new.items() if row["origin"] == origin}
            if origin == "bros":
                for stock, (row, _, _) in reviewed.items():
                    if row["name"] in rows:
                        found.add(stock)
            unchanged = {name: row for name, row in old.items() if row["origin"] == origin}
            if rows == unchanged:
                continue
            wanted = {(row["sha256"],) for row in rows.values()}
            contents = {} if origin in repositories else records(database, wanted)
            contents.update({(row["sha256"],): data for row, data, _ in reviewed.values()} | shell | added)
            path = matrix / relative
            path.unlink(missing_ok=origin in repositories)
            write_db(path, {f"{name}-{row['version']}": contents[(row["sha256"],)] for name, row in rows.items()})
            verify_database(path, origin, new)
            replacement = pin(path) | {"cache": pinned["cache"]}
            if factory == LEXAR:
                manifest["lexar_welcome"]["extra_databases"][variant] = replacement
            else:
                manifest["profiles"][variant][origin] = replacement
        if factory == LEXAR:
            verify_database(matrix / profile_db_path(target, "bros"), "bros", new)
        if "bros" in origins:
            if shell:
                inspect_payload(args.shell, manifest["qoopa"], matrix / profile_db_path(target, "bros"))
            for stock, (row, _, archive) in reviewed.items():
                if row["name"] in new:
                    inspect_payload(archive, row, matrix / profile_db_path(target, "bros"), stock=stock)

    for groups in profiles():
        regenerate(list(groups), None, before["profiles"][profile_name(groups)].keys())
        if "lexar_welcome" in before and "welcome" in groups:
            regenerate(list(groups), LEXAR, ["extra"])
    require(found == reviewed.keys(), "Every submitted house package must replace a package in a signed profile.")
    (matrix.parent / "fixed-release.json").write_text(json.dumps(manifest, sort_keys=True, indent=2) + "\n")
    # Keep unrelated attachments (including distro source) and the current
    # package of each fork. Undo uses the prior generation's own checkpoint.
    listed = source.parent / "publish-assets.json"
    entries = load_json(listed.read_bytes()) if listed.is_file() else []
    attachments = {row["name"]: row for row in entries}
    require(len(attachments) == len(entries), "Repeated attachment name.")
    for stock, entry in houses.items():
        if stock not in reviewed:
            package = entry["package"]
            name = package_blob(package)
            path = source / "packages" / name
            if not path.exists():
                path = source / "packages" / package["filename"]
            require(pin(path) == {k: package[k] for k in ("sha256", "size")},
                    f"Inherited package differs from its pin for {stock}.")
            stage_file(path, matrix / "packages", name)
    sources = {row["source"]["name"] for row in houses.values()}
    for prior in house_rows(before).values():
        name = prior["source"]["name"]
        if name not in sources:
            attachments.pop(name, None)
    for row in houses.values():
        item = row["source"]
        name = item["name"]
        require(attachments.get(name, item) == item, f"Conflicting attachment pin for {name}.")
        attachments[name] = item
        embedded = matrix / "sources" / name
        if embedded.exists():
            # Migrate sources carried in an older generation at the first cut.
            require(pin(embedded) == {k: item[k] for k in ("sha256", "size")},
                    f"Base source differs from its pin for {name}.")
            stage_file(embedded, args.attach_sources)
    if (matrix / "sources").exists():
        shutil.rmtree(matrix / "sources")
    (matrix.parent / "publish-assets.json").write_text(
        json.dumps(sorted(attachments.values(), key=lambda r: r["name"]), sort_keys=True, indent=1) + "\n")
    inherited = args.base / ORIGIN_FILE
    text = inherited.read_text() if inherited.is_file() else None
    current = signed_origin(text) or PUBLIC_STABLE
    url = args.origin or current
    if url != current:
        require(args.move_source_from == current, "Use --move-source-from with the predecessor's signed update URL.")
        migration = json.dumps({"from": current, "to": url}, sort_keys=True) + "\n"
        signed_source_migration(migration)
        (output / SOURCE_MIGRATION_FILE).write_text(migration)
    else:
        require(args.move_source_from is None, "A source move needs a different URL in --origin.")
    origin = json.dumps({"source": url}, sort_keys=True) + "\n"
    signed_origin(origin)
    (output / ORIGIN_FILE).write_text(origin)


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
            database = config.parent / "repo-bros.db"
            inspect_payload(payload, manifest["qoopa"], database)
            for stock, entry in house_rows(manifest).items():
                package = entry["package"]
                if package["name"] not in rows:
                    continue
                archive = write_blob(work, args.commit, f"{HOUSE_DIRECTORY}/packages/{package_blob(package)}",
                                     work / package["filename"], package["size"])
                require(pin(archive) == {key: package[key] for key in ("sha256", "size")},
                        f"The signed bundle carries a different archive for {package['name']}.")
                inspect_payload(archive, package, database, stock=stock)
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
    house = commands.add_parser("house", help="assemble the next generation with pinned house package replacements")
    house.add_argument("--base", type=Path, required=True, help="qualified predecessor tree with a fixed package matrix")
    house.add_argument("--sequence", type=int, required=True)
    house.add_argument("--minimum-base", type=int, required=True)
    house.add_argument("--house-package", nargs=2, action="append", default=[], metavar=("STOCK[=HOUSE]", "RECEIPT"))
    house.add_argument("--halfpipe-libraries", type=Path, help="directory of locked Hypr library archives")
    house.add_argument("--shell", type=Path, help="newer bros-qoopa archive to ship in place of the predecessor's")
    house.add_argument("--addition", nargs=2, action="append", default=[], metavar=("REPOSITORY", "PACKAGE"),
                       help="add a distribution package to every profile, with its signature beside it as PACKAGE.sig")
    house.add_argument("--include-group", nargs=2, action="append", default=[], metavar=("GROUP", "ARCHIVES"),
                       help="give every profile a locked group (steam), from a folder or sealed tar of its archives")
    house.add_argument("--origin", help="set the signed anonymous HTTPS Git update URL")
    house.add_argument("--move-source-from", help="authorize migration from the predecessor's exact update URL")
    house.add_argument("--allow-unreproduced-qa", action="store_true")
    house.add_argument("--attach-sources", type=Path,
                       help="write corresponding sources here and pin them as release attachments")
    house.add_argument("destination", type=Path)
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
        elif args.command == "house":
            if args.attach_sources is None:
                args.attach_sources = destination.with_name(destination.name + "-sources")
            require(not args.attach_sources.resolve().is_relative_to(destination.resolve()),
                    "Stage source attachments outside the release overlay.")
            house_candidate(args, output)
        else:
            assemble(args, output)
        output.rename(destination)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, UpdateError, tarfile.TarError, subprocess.SubprocessError) as error:
        sys.exit(f"Fixed release stage: {error}")
