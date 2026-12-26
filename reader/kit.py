"""Read Aloud’s own folder: Orca and a voice, unpacked from Arch’s packages. Nothing in it is installed.

`packages` pins each file by its hash and names the parts the reader needs: folders (`x/`), libraries (`x.so`, with every
version ending) and single files. The rest of a package is left out.
"""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile

LIST = Path(__file__).resolve().parent / "packages"
ARCHIVE = "https://archive.archlinux.org/packages"   # Arch keeps every version here
FOLDER = Path(os.getenv("XDG_DATA_HOME") or Path.home() / ".local/share") / "bros-reader"
VOICE = """\
# One voice, and no log: it would grow by megabytes a minute, in memory.
LogLevel 0
AddModule "espeak-ng" "sd_espeak-ng" "espeak-ng.conf"
DefaultModule espeak-ng
SymbolsPreproc "char"
SymbolsPreprocFile "gender-neutral.dic"
SymbolsPreprocFile "font-variants.dic"
SymbolsPreprocFile "symbols.dic"
SymbolsPreprocFile "emojis.dic"
SymbolsPreprocFile "orca.dic"
SymbolsPreprocFile "orca-chars.dic"
"""
SITE = "usr/lib/python%d.%d/site-packages" % sys.version_info[:2]


def fits(folder=FOLDER):
    """Whether the folder holds what this release asks for."""
    try:
        return (folder / "packages").read_bytes() == LIST.read_bytes()
    except OSError:
        return False


def works(folder=FOLDER):
    """Whether this Python can still start it, whichever release it came with."""
    return (folder / SITE / "orca").is_dir()


def needed(name, keep, languages):
    if name.endswith(".opt-1.pyc") or not any(name.startswith(part) if part.endswith(("/", ".so")) else name == part for part in keep):
        return False
    parts = name.split("/")
    return "locale" not in parts[:-1] or parts[parts.index("locale") + 1] in languages


def download(files, into):
    subprocess.run(["curl", "-fsS", "--proto", "=https", "--retry", "2", "--connect-timeout", "20", "--remote-name-all", "--output-dir", into,
                    *(f"{ARCHIVE}/{file[0]}/{file.rsplit("-", 3)[0]}/{file}" for file in files)], check=True, stdin=subprocess.DEVNULL)


def fetch():
    """Get the packages, check every one, then put the new folder in the old one’s place. Any failure leaves the old one."""
    rows = [line.split() for line in LIST.read_text().splitlines()]
    own = next((os.environ[k] for k in ("LC_ALL", "LC_MESSAGES", "LANG") if os.getenv(k)), "").split(".")[0]
    languages = {"base", "en", own, own.split("_")[0]}
    FOLDER.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".bros-reader-", dir=FOLDER.parent) as work:
        new = Path(work) / "new"
        new.mkdir()
        download([file for _, file, *_ in rows], work)
        for pin, file, *keep in rows:
            with open(Path(work) / file, "rb") as package:
                if hashlib.file_digest(package, "sha256").hexdigest() != pin:
                    raise ValueError(f"{file} isn’t the file this release names.")
                package.seek(0)
                with tarfile.open(fileobj=package, mode="r|zst") as tar:
                    for part in tar:
                        if not part.isdir() and needed(part.name, keep, languages):
                            tar.extract(part, new, filter="data")
        (new / "etc/speech-dispatcher/speechd.conf").write_text(VOICE)
        # The voice looks for its symbols beside its settings.
        (new / "etc/speech-dispatcher/locale").symlink_to("../../usr/share/speech-dispatcher/locale")
        subprocess.run(["glib-compile-schemas", new / "usr/share/glib-2.0/schemas"], check=True)
        shutil.copyfile(LIST, new / "packages")
        remove()
        new.rename(FOLDER)


def remove():
    if FOLDER.exists():
        shutil.rmtree(FOLDER)
