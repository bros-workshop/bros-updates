#!/usr/bin/env python3
"""Make the files a speech kit release carries, and the pins that go with them. It uploads nothing.

   python3 speakeasy/tools/make-kit.py FULL SMALL WAKE PIECES TO

FULL     the full model and venv/, as in ~/.local/share/parakeet
SMALL    the small model: model.int8.onnx and tokens.txt
WAKE     Hey Bro's model, the folder bigbro/wake.py names
PIECES   a Python folder with sentencepiece in it, which Hey Bro needs too
TO       gets the Python part as one archive, copies of the models, and SHA256SUMS

speakeasy/kit.json gets the sizes and hashes. The same files always make the same archive."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE.parent / "bigbro"))
import wake  # noqa: E402
MODEL, SMALL = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8", "parakeet-tdt-ctc-110m-int8"
PACKAGES = ("numpy", "numpy.libs", "sherpa_onnx", "sherpa_onnx.libs")
SKIP = ("__pycache__", "tests", "include", "f2py", "testing", "_pyinstaller")
NOT = (".pyi", ".pyc", ".a", ".lib", "libsherpa-onnx-c-api.so", "libsherpa-onnx-cxx-api.so")


def wanted(path, site):
    parts = path.relative_to(site).parts
    return path.is_file() and not set(parts) & set(SKIP) and not path.name.endswith(NOT)


def main(*folders):
    source, small, hey_bro, pieces, target = (Path(folder).expanduser() for folder in folders)
    target.mkdir(parents=True, exist_ok=True)
    site = next((source / "venv/lib").glob("python3.*/site-packages"))
    python = site.parent.name.removeprefix("python")
    roots = [site / name for name in PACKAGES] + sorted(site.glob("numpy-*.dist-info")) + sorted(site.glob("sherpa_onnx*.dist-info"))
    archive = target / f"speech-kit-python{python}.tar.xz"
    into = f"lib/python{python}/site-packages/"
    files = {into + str(path.relative_to(site)): path for root in roots for path in root.rglob("*") if wanted(path, site)}
    files |= {into + str(path.relative_to(pieces)): path for root in pieces.glob("sentencepiece*") for path in root.rglob("*")
              if wanted(path, pieces) and path.suffix != ".cc"}
    files |= {f"share/hey-bro/{path.name}": path for path in wake.files(hey_bro).values()}
    with tarfile.open(archive, "w:xz", preset=6) as kit:
        for name, path in sorted(files.items()):
            info = kit.gettarinfo(path, name)
            info.uid = info.gid = info.mtime = 0
            info.uname = info.gname = ""
            info.mode = 0o644
            with path.open("rb") as data:
                kit.addfile(info, data)

    def pin(name, original=None, **more):
        if original:
            subprocess.run(["cp", "--reflink=auto", "--no-preserve=mode", str(original), str(target / name)], check=True)
        with (target / name).open("rb") as data:
            return dict(name=name, **more, bytes=(target / name).stat().st_size, sha256=hashlib.file_digest(data, "sha256").hexdigest())
    pins = dict(tag="speech-kit-1", python=python,
                python_part=[pin(archive.name, unpacked=sum(path.stat().st_size for path in files.values()))],
                small=dict(model=SMALL, files=[pin("small-tokens.txt", small / "tokens.txt"), pin("small-model.int8.onnx", small / "model.int8.onnx")]),
                full=dict(model=MODEL, files=[pin(name, source / MODEL / name) for name in ("tokens.txt", "decoder.int8.onnx", "joiner.int8.onnx", "encoder.int8.onnx")]))
    (HERE / "kit.json").write_text(json.dumps(pins, indent=2) + "\n")
    rows = pins["python_part"] + pins["small"]["files"] + pins["full"]["files"]
    (target / "SHA256SUMS").write_text("".join(f"{row['sha256']}  {row['name']}\n" for row in rows))
    whole = {which: sum(row["bytes"] for row in pins["python_part"] + pins[which]["files"]) / 1e6 for which in ("small", "full")}
    print(f"{archive.name}: {archive.stat().st_size / 1e6:.1f} MB. Small kit {whole['small']:.0f} MB, full kit {whole['full']:.0f} MB, "
          f"{len(rows)} files to upload, {sum(row['bytes'] for row in rows) / 1e6:.0f} MB.")


if __name__ == "__main__":
    main(*sys.argv[1:])
