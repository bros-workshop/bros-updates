#!/usr/bin/env python3
"""Generate core/update/system-packages.json for Pacman archives and detached signatures."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from update_packages import BUNDLE, parse


def describe(path, source):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        size = stream.tell()
    return source | {"size": size, "sha256": digest}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--certificate", type=Path, required=True)
    parser.add_argument("--fingerprint", required=True)
    parser.add_argument("--asset-base", help="optional public HTTPS directory for the archives and signatures")
    parser.add_argument("archives", type=Path, nargs="+")
    opts = parser.parse_args()
    directory = (Path.cwd() / BUNDLE).resolve()

    def bundled(path):
        if path.is_symlink() or path.resolve().parent != directory:
            parser.error(f"Commit {path.name} directly under {BUNDLE}/.")
        return {"path": f"{BUNDLE}/{path.name}"}

    def source(path):
        if opts.asset_base:
            return {"url": f'{opts.asset_base.rstrip("/")}/{quote(path.name, safe="")}'}
        return bundled(path)

    entries = []
    for archive in opts.archives:
        if not archive.name.endswith(".pkg.tar.zst"):
            parser.error("Use a .pkg.tar.zst package archive.")
        signature = archive.with_name(archive.name + ".sig")
        result = subprocess.run(["pacman", "-Qip", "--", archive], check=True, capture_output=True,
                                text=True, env=os.environ | {"LC_ALL": "C"})
        info = {key.strip(): val.strip() for line in result.stdout.splitlines() if ":" in line
                for key, val in [line.split(":", 1)]}
        entries.append({"name": info["Name"], "version": info["Version"], "arch": info["Architecture"],
                        "archive": describe(archive, source(archive)),
                        "signature": describe(signature, source(signature))})
    manifest = {"format": 1, "fingerprint": opts.fingerprint.upper(),
                "certificate": describe(opts.certificate, bundled(opts.certificate)), "packages": entries}
    result = json.dumps(manifest, indent=2)
    parse(result)
    print(result)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, subprocess.SubprocessError) as error:
        print(f"package-manifest: {error}", file=sys.stderr)
        sys.exit(1)
