#!/usr/bin/env python3
"""Stage and replay an Arch package build in a disposable offline container."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile


COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
SHA256 = re.compile(r"[0-9a-f]{64}")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+-]*")
PACKAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.+:-]*\.pkg\.tar\.zst")
BUILD_PATH = re.compile(r"/var/tmp/(?:[a-zA-Z0-9_-]+/)*[a-zA-Z0-9_-]+")
ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "C.UTF-8", "TZ": "UTC", "GIT_CONFIG_NOSYSTEM": "1",
       "GIT_CONFIG_GLOBAL": "/dev/null"}
SANDBOX = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
           "--hostname", "bros-builder"]
HOST_SANDBOX = SANDBOX + [
    "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib",
    "--symlink", "usr/lib", "/lib64", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
]


def need(condition, message):
    if not condition:
        raise ValueError(message)


def command(*args, **kwargs):
    return subprocess.run(args, env=ENV, check=True, **kwargs)


def settings(**variables):
    return [field for key, value in (ENV | variables).items() for field in ("--setenv", key, str(value))]


def git(directory, *args):
    return command("/usr/bin/git", "--no-replace-objects", "-C", directory, *args,
                   stdout=subprocess.PIPE, text=True).stdout


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pin(path):
    need(stat.S_ISREG(path.lstat().st_mode), f"Expected a regular file: {path.name}")
    return {"name": path.name, "sha256": sha256(path), "size": path.stat().st_size}


def write_json(path, contents):
    path.write_text(json.dumps(contents, sort_keys=True, indent=2) + "\n", encoding="utf-8")


SCHEMA = Path(__file__).with_name("house-build.schema.json")
KINDS = {"object": dict, "array": list, "string": str, "boolean": bool}


def kind_ok(value, kind):
    if kind == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, KINDS[kind])


def check_schema(value, schema, root, where, errors):
    """The subset of JSON Schema 2020-12 that house-build.schema.json uses."""
    if "$ref" in schema:
        target = root
        for part in schema["$ref"][2:].split("/"):
            target = target[part]
        check_schema(value, target, root, where, errors)
    if "type" in schema and not kind_ok(value, schema["type"]):
        return errors.append(f"{where}: expected {schema['type']}")
    if "const" in schema and (value != schema["const"] or type(value) is not type(schema["const"])):
        errors.append(f"{where}: must be {schema['const']!r}")
    if "enum" in schema and not any(value == item and type(value) is type(item) for item in schema["enum"]):
        errors.append(f"{where}: must be one of {schema['enum']}")
    if isinstance(value, str) and "pattern" in schema and not re.search(schema["pattern"], value):
        errors.append(f"{where}: does not match {schema['pattern']}")
    if kind_ok(value, "integer") and "minimum" in schema and value < schema["minimum"]:
        errors.append(f"{where}: below {schema['minimum']}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            errors.append(f"{where}: needs at least {schema['minItems']} items")
        for index, item in enumerate(value):
            if "items" in schema:
                check_schema(item, schema["items"], root, f"{where}[{index}]", errors)
    if isinstance(value, dict):
        errors.extend(f"{where}: missing {key}" for key in schema.get("required", ()) if key not in value)
        properties = schema.get("properties", {})
        extra = schema.get("additionalProperties", True)
        for key, item in value.items():
            if key in properties:
                check_schema(item, properties[key], root, f"{where}.{key}", errors)
            elif extra is False:
                errors.append(f"{where}: unknown field {key}")
            elif isinstance(extra, dict):
                check_schema(item, extra, root, f"{where}.{key}", errors)
    if "if" in schema:
        probe = []
        check_schema(value, schema["if"], root, where, probe)
        if not probe and "then" in schema:
            check_schema(value, schema["then"], root, where, errors)


def verify_receipt(receipt):
    """Raise ValueError unless the receipt is a valid format 1 or 2 house-build.json."""
    errors = []
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    check_schema(receipt, schema, schema, "receipt", errors)
    need(not errors, "; ".join(errors))
    need(receipt["reproduced"] is True, "receipt.reproduced must be true")
    names = [package["name"] for package in receipt["packages"]]
    need(len(set(names)) == len(names), "receipt.packages repeats a name")
    if receipt.get("format") == 2:
        shipped = [package["name"] for package in receipt["packages"] if package.get("ship") is True]
        need(shipped == [receipt["ship"]], "exactly one package, the one named by ship, may carry ship true")
        need(all(package.get("ship") is False for package in receipt["packages"] if package["name"] != receipt["ship"]),
             "every package other than the shipped one must carry ship false")


def source_inputs(fork, revision, output, scratch):
    need(NAME.fullmatch(fork.name) and COMMIT.fullmatch(revision),
         "Supply a named fork checkout and its full commit ID.")
    # A fork's staging script runs only from the committed snapshot, with no
    # network, host home, or write access to any original repository.
    committed = scratch / "fork"
    committed.mkdir()
    git(committed, "init", "--quiet")
    git(committed, "-c", "protocol.file.allow=always", "fetch", "--quiet", "--no-tags", "--depth=1",
        str(fork), revision)
    git(committed, "-c", "core.hooksPath=/dev/null", "checkout", "--quiet", "--detach", revision)
    tree = git(committed, "ls-tree", "-r", revision).splitlines()
    need(not any(line.startswith("160000 ") for line in tree),
         "Import required submodule sources at their exact pins before building.")
    stage = committed / "packaging/stage-build"
    need(stat.S_ISREG(stage.lstat().st_mode), "The fork needs a regular packaging/stage-build.")
    timestamp = int(git(committed, "show", "-s", "--format=%ct", revision).strip())
    command(*HOST_SANDBOX, *settings(HOME="/tmp"), "--ro-bind", committed, "/source",
            "--bind", output, "/out", "--remount-ro", "/", "--", "/usr/bin/bash",
            "/source/packaging/stage-build", "/out/build-input", revision)
    inputs = output / "build-input"
    need(inputs.is_dir() and not inputs.is_symlink(), "The fork did not create build-input.")
    need((inputs / "PKGBUILD").is_file(), "The fork did not stage a PKGBUILD.")
    for path in inputs.rglob("*"):
        need(stat.S_ISDIR(path.lstat().st_mode) or stat.S_ISREG(path.lstat().st_mode),
             f"Unsupported staged file: {path.relative_to(inputs)}")
    # The frozen Quickshell fork predates the signed replacement policy.
    # Keep its source and identity intact and include the exact shipping
    # recipe and its updated checksum in the corresponding-source archive.
    if revision == "b3c489d96aaa108ccd859b001b04d67a9d2e6f2f":
        recipe = inputs / "PKGBUILD"
        need(sha256(recipe) == "77f02802a620171030092398f2c290a97f15e3c2a4854533c24c5509590a39cd",
             "Unexpected Quickshell qualification recipe.")
        recipe.write_text(recipe.read_text().replace("BrOS Qt Quick desktop shell runtime",
                                                      "Panel Kit, the BrOS Qt Quick desktop runtime")
                          .replace("conflicts=(quickshell)", "conflicts=(quickshell)\nreplaces=(quickshell)"))
        (inputs / "SHA256SUMS").write_text("".join(
            f"{sha256(inputs / name)}  {name}\n" for name in ("PKGBUILD", "quickshell.tar.gz", "build-identity")))
    picked = {"fork_commit": revision, "source_date_epoch": timestamp}
    write_json(scratch / "source.json", picked)
    shutil.copyfile(Path(__file__), scratch / "house-package-build.py")
    shutil.copyfile(SCHEMA, scratch / SCHEMA.name)
    archive = output / f"{fork.name}-{revision[:12]}-source.tar.gz"
    with archive.open("xb") as target, gzip.GzipFile(filename="", fileobj=target, mode="wb", mtime=0) as compressed:
        args = ["/usr/bin/tar", "--format=gnu", "--sort=name", f"--mtime=@{timestamp}",
                "--owner=0", "--group=0", "--numeric-owner", "--exclude=fork/.git",
                "-cf", "-", "-C", scratch, "source.json", "house-package-build.py", SCHEMA.name, "fork",
                "-C", output, "build-input"]
        with subprocess.Popen(args, env=ENV, stdout=subprocess.PIPE) as tar:
            shutil.copyfileobj(tar.stdout, compressed)
            need(tar.wait() == 0, "Could not preserve the complete corresponding source.")
    return picked | {"source": pin(archive)}


def expand_builder(archive, expected, root):
    need(SHA256.fullmatch(expected), "Supply the pinned SHA-256 for the frozen Arch builder archive.")
    root.mkdir()
    with archive.open("rb") as stream:
        need(stat.S_ISREG(os.fstat(stream.fileno()).st_mode), "The builder image must be a regular archive.")
        need(hashlib.file_digest(stream, "sha256").hexdigest() == expected,
             "The frozen Arch builder archive differs from its pin.")
        stream.seek(0)
        command(*HOST_SANDBOX, "--bind", root, "/builder", "--remount-ro", "/", "--",
                "/usr/bin/bsdtar", "-xf", "-", "-C", "/builder", "--no-same-owner", "--no-same-permissions",
                stdin=stream)
    need((root / "usr/bin/makepkg").is_file(), "The builder archive must contain Arch /usr/bin/makepkg.")


def build_once(root, inputs, scratch, output, install_path, timestamp, attempt):
    work = scratch / f"build-{attempt}"
    shutil.copytree(inputs, work)
    with (output / f"build-{attempt}.log").open("xb") as log:
        command(*SANDBOX, "--ro-bind", root, "/", "--proc", "/proc", "--dev", "/dev",
                "--tmpfs", "/tmp", "--tmpfs", "/run", "--tmpfs", "/var/tmp", "--dir", "/tmp/home",
                "--bind", work, install_path, "--chdir", install_path,
                *settings(HOME="/tmp/home", TMPDIR="/tmp", SOURCE_DATE_EPOCH=timestamp),
                "--", "/usr/bin/makepkg", "--noconfirm", "--nosign", "--cleanbuild", "--clean", "--log",
                stdout=log, stderr=subprocess.STDOUT)
    packages = {}
    for path in sorted(work.glob("*.pkg.tar.zst")):
        need(PACKAGE.fullmatch(path.name), f"Invalid package artifact name: {path.name}")
        packages[path.name] = pin(path)
    need(packages, "The build did not produce a package archive.")
    return work, packages


def build(args, staged, scratch, output):
    need(BUILD_PATH.fullmatch(args.build_path), "Use a stable build path beneath /var/tmp.")
    root = scratch / "builder"
    expand_builder(args.builder, args.builder_sha256, root)
    inputs = output / "build-input"
    timestamp = staged["source_date_epoch"]
    first, packages = build_once(root, inputs, scratch, output, args.build_path, timestamp, 1)
    second, repeated = build_once(root, inputs, scratch, output, args.build_path, timestamp, 2)
    if packages != repeated:
        write_json(output / "differences.json", {"first": packages, "second": repeated})
        for name in repeated:
            shutil.copyfile(second / name, output / f"second-{name}")
        for name in packages:
            shutil.copyfile(first / name, output / f"first-{name}")
        raise ValueError("The two clean builds differ. See differences.json and both sets of artifacts.")
    for name in packages:
        shutil.copyfile(first / name, output / name)
    need(args.ship in packages, "--ship must name a package the build produced.")
    stock = json.loads(args.stock.read_text(encoding="utf-8"))
    extra = json.loads(args.extra.read_text(encoding="utf-8")) if args.extra else {}
    need(isinstance(stock, dict) and isinstance(extra, dict), "--stock and --extra must hold JSON objects.")
    need(not set(extra) & {"format", "stock", "ship", "packages", "reproduced", "source", "build_path"},
         "--extra may not override fields the build writes.")
    receipt = staged | extra | {
        "format": 2, "stock": stock, "ship": args.ship,
        "builder_sha256": args.builder_sha256,
        "builder_material": {"kind": "rootfs-archive", "name": args.builder.name},
        "build_path": args.build_path,
        "reproduced": True,
        "packages": [value | {"ship": name == args.ship} for name, value in packages.items()],
    }
    verify_receipt(receipt)
    write_json(output / "house-build.json", receipt)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("stage", "build"):
        sub = commands.add_parser(action)
        sub.add_argument("--fork", type=Path, required=True)
        sub.add_argument("--commit", required=True)
        sub.add_argument("--output", type=Path, required=True, help="new directory for results and logs")
        if action == "build":
            sub.add_argument("--builder", type=Path, required=True, help="prepared Arch rootfs archive")
            sub.add_argument("--builder-sha256", required=True)
            sub.add_argument("--build-path", default="/var/tmp/bros-build")
            sub.add_argument("--ship", required=True, help="name of the one package to ship")
            sub.add_argument("--stock", type=Path, required=True, help="JSON: stock name, version, arch, origin")
            sub.add_argument("--extra", type=Path, help="JSON: fork, builder, metadata, abi, audit, pinned_files")
    verify = commands.add_parser("verify", help="validate a house-build.json (format 1 or 2)")
    verify.add_argument("receipt", type=Path)
    args = parser.parse_args()
    if args.action == "verify":
        try:
            verify_receipt(json.loads(args.receipt.read_text(encoding="utf-8")))
        except (OSError, ValueError) as error:
            parser.exit(1, f"House package build: {error}\n")
        return print("receipt ok")
    try:
        need(os.geteuid() != 0, "Run the builder as an ordinary user.")
        os.umask(0o022)
        fork = args.fork.resolve(strict=True)
        output = args.output.resolve()
        output.mkdir(mode=0o700)
        with tempfile.TemporaryDirectory(prefix=".scratch-", dir=output) as directory:
            scratch = Path(directory)
            staged = source_inputs(fork, args.commit, output, scratch)
            write_json(output / "source.json", staged)
            if args.action == "build":
                build(args, staged, scratch, output)
        print(output / ("house-build.json" if args.action == "build" else "source.json"))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"House package build: {error}\n")


if __name__ == "__main__":
    main()
