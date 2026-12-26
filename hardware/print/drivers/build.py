"""Build one of the drivers beside this file from its source, twice, with nothing online.

build.py BUILDER SHA256 STORE DRIVER OUTPUT

BUILDER is make-house-builder.py's archive, made with the packages in SHA256SUMS. STORE is the source store
that ../sources.py uses. OUTPUT gets the package for pack.py, its build log and the recipe for the store.
"""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import sources

spec = importlib.util.spec_from_file_location("house", HERE.parents[2] / "core/tools/house-package-build.py")
house = importlib.util.module_from_spec(spec)
spec.loader.exec_module(house)


def recipe(driver, output, inputs, root):
    """The recipe as the source store keeps it, with the .SRCINFO that names its checksums."""
    text = subprocess.run([*house.SANDBOX, "--ro-bind", root, "/", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
                           "--bind", inputs, "/mnt", "--chdir", "/mnt", *house.settings(HOME="/tmp"),
                           "--", "/usr/bin/makepkg", "--printsrcinfo"], check=True, capture_output=True).stdout
    files = {f"{driver}/PKGBUILD": (inputs / "PKGBUILD").read_bytes(), f"{driver}/.SRCINFO": text}
    info = {key: value for key, _, value in (line.strip().partition(" = ") for line in text.decode().splitlines())}
    path = output / f"recipe-{driver}-{info['pkgver']}-{info['pkgrel']}.tar.gz"
    path.write_bytes(sources.tar_bytes(files, EPOCH))
    return path


EPOCH = 1798070400


def main(builder, checksum, store, driver, output):
    builder, store, output = Path(builder), Path(store).resolve(), Path(output).resolve()
    with tempfile.TemporaryDirectory(prefix=".build-", dir=output) as directory:
        scratch = Path(directory)
        root, inputs = scratch / "builder", scratch / "inputs"
        house.expand_builder(builder, checksum, root)
        inputs.mkdir()
        shutil.copyfile(HERE / driver / "PKGBUILD", inputs / "PKGBUILD")
        made = recipe(driver, output, inputs, root)
        for filename, _, algorithm, wanted in sources.upstream(sources.read_recipe(made)[1]):
            data = (store / f"source-{driver}" / filename).read_bytes()
            house.need(sources.digest(data, algorithm) == wanted, f"{filename} differs from the recipe.")
            (inputs / filename).write_bytes(data)
        first, packages = house.build_once(root, inputs, scratch, output, "/var/tmp/bros-print-driver", EPOCH, 1)
        _, again = house.build_once(root, inputs, scratch, output, "/var/tmp/bros-print-driver", EPOCH, 2)
        house.need(packages == again, "The two builds differ.")
        for name, row in packages.items():
            shutil.copyfile(first / name, output / name)
            print(json.dumps(row))


if __name__ == "__main__":
    if len(sys.argv) != 6:
        raise SystemExit(__doc__)
    main(*sys.argv[1:])
